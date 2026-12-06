#!/usr/bin/env python3
"""Local MP4 audio-tail patch. Reject layouts whose offsets we cannot prove safe."""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from dataclasses import dataclass

COMMENT = 'Patched by Compressbase'
BLOCKED = set(b'moof mfra sidx ssix mvex pssh senc saio saiz iloc encv enca sinf schm tenc stz2 cmov'.split())
CONTAINERS = set(b'moov trak mdia minf stbl edts dinf udta ilst'.split())
RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)
LIMIT = 5_000_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(data, at, width=4):
    require(0 <= at <= len(data) - width, 'Truncated integer')
    return int.from_bytes(data[at:at+width], 'big')


@dataclass
class Box:
    name: bytes
    start: int
    data: int
    end: int
    zero: bool


def boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    require(0 <= start <= end <= len(data), 'Invalid container bounds')
    while start < end:
        require(end - start >= 8, 'Truncated box header')
        size = number(data, start)
        name = data[start+4:start+8]
        header = 16 if size == 1 else 8
        require(end - start >= header, 'Truncated extended box')
        zero = size == 0
        size = number(data, start+8, 8) if size == 1 else end-start if zero else size
        require(header <= size <= end-start, 'Box exceeds container')
        require(name not in BLOCKED, f'Unsupported MP4 box: {name!r}')
        yield Box(name, start, start+header, start+size, zero)
        start += size


def children(data, box, skip=0):
    return list(boxes(data, box.data+skip, box.end))


def only(items, *names, optional=False):
    matches = [b for b in items if b.name in names]
    if optional and not matches:
        return None
    require(len(matches) == 1, f'Expected exactly one of {names!r}')
    return matches[0]


def packed(name, body):
    size = len(body)+8
    if size < 2**32:
        return struct.pack('>I4s', size, name)+body
    return struct.pack('>I4sQ', 1, name, size+8)+body


def raw(data, box):
    return data[box.start:box.end]


def audit(data, item, depth=0):
    require(depth < 16, 'Excessive box nesting')
    if item.name in CONTAINERS or item.name == b'meta':
        for child in children(data, item, 4 if item.name == b'meta' else 0):
            audit(data, child, depth+1)


def rows(data, box, width, max_count=LIMIT):
    p = box.data
    require(box.end-p >= 8 and number(data, p) == 0, f'Invalid full box {box.name!r}')
    count = number(data, p+4)
    require(count <= max_count and box.end == p+8+count*width, f'Invalid table {box.name!r}')
    return p+8, count


def descriptors(data, start, end):
    while start < end:
        tag = data[start]
        start += 1
        size = 0
        for _ in range(4):
            require(start < end, 'Truncated MPEG-4 descriptor')
            byte = data[start]
            start += 1
            size = (size << 7) | (byte & 127)
            if byte < 128:
                break
        else:
            raise ValueError('Invalid descriptor length')
        require(start+size <= end, 'Descriptor exceeds parent')
        yield tag, start, start+size
        start += size


def descriptor(data, start, end, wanted):
    matches = [(a,b) for tag,a,b in descriptors(data,start,end) if tag == wanted]
    require(len(matches) == 1, f'Missing or duplicate MPEG-4 descriptor {wanted}')
    return matches[0]


def aac_index(data, entry):
    p = entry.data
    require(entry.end-p >= 28 and number(data,p+8,2) == 0 and number(data,p+16,2) in (1,2),
            'Unsupported AAC sample entry')
    esds = only(children(data,entry,28),b'esds')
    require(esds.end-esds.data >= 4 and number(data,esds.data) == 0, 'Invalid ESDS')
    start,end = descriptor(data,esds.data+4,esds.end,3)
    require(end-start >= 3 and data[start+2] & 0xe0 == 0, 'Unsupported ES descriptor flags')
    start,end = descriptor(data,start+3,end,4)
    require(end-start >= 13 and data[start] == 0x40 and data[start+1] >> 2 == 5, 'Not MPEG-4 AAC')
    start,end = descriptor(data,start+13,end,5)
    require(2 <= end-start <= 16, 'Unsupported AudioSpecificConfig length')
    config = number(data,start,2)
    idx = (config >> 7) & 15
    require(config >> 11 == 2 and idx < len(RATES) and (config >> 3) & 15 in (1,2)
            and config & 7 == 0 and number(data,p+24) == RATES[idx]*65536,
            'Expected AAC-LC mono/stereo, 1024-sample frames and matching sample rate')
    suffix = ''.join(f'{x:08b}' for x in data[start+2:end]).rstrip('0')
    require(suffix in ('', '0101011011100101'), 'Unsupported AAC extension configuration')
    return idx


def tail_payload(index):
    # ISO AAC syntax: ID_PCE, LC profile, frequency index, two LFE tags,
    # no other channels or mixdowns, zero comment length, two empty LFE
    # individual_channel_stream elements, then ID_END and byte alignment.
    def align(bits):
        return bits + '0' * (-len(bits) % 8)
    tags = (2, 5)
    pce = f'101000001{index:04b}' + '0'*12 + '10' + '0'*10
    pce += ''.join(f'{tag:04b}' for tag in tags)
    elements = ''.join(f'011{tag:04b}' + '0'*22 for tag in tags)
    bits = align(align(pce) + '0'*8 + elements + '111')
    return int(bits,2).to_bytes(len(bits)//8,'big')


@dataclass
class Track:
    kind: bytes
    offsets_box: Box
    runs_box: Box
    sizes_box: Box
    sizes: list
    chunks: list
    rate_index: int | None


def read_track(data, track, mdats):
    media = children(data,only(children(data,track),b'mdia'))
    handler = only(media,b'hdlr')
    require(handler.end-handler.data >= 12, 'Truncated handler')
    kind = data[handler.data+8:handler.data+12]
    require(kind in (b'vide',b'soun'), 'Only conventional video/audio tracks are supported')
    info = children(data,only(media,b'minf'))
    refs = only(children(data,only(info,b'dinf')),b'dref')
    ref = only(children(data,refs,8),b'url ')
    require(number(data,refs.data)==0 and number(data,refs.data+4)==1 and ref.end-ref.data==4
            and number(data,ref.data)==1, 'External data references not supported')
    table = children(data,only(info,b'stbl'))
    desc = only(table,b'stsd')
    entry = only(children(data,desc,8),*( (b'avc1',b'avc3') if kind==b'vide' else (b'mp4a',) ))
    require(number(data,desc.data)==0 and number(data,desc.data+4)==1 and entry.end-entry.data>=8
            and number(data,entry.data+6,2)==1, 'Unsupported sample descriptions')
    children(data,entry,78 if kind==b'vide' else 28)
    sz, sc, off, ts = (only(table,*names) for names in ((b'stsz',),(b'stsc',),(b'stco',b'co64'),(b'stts',)))
    require(sz.end-sz.data>=12 and number(data,sz.data)==0, 'Invalid sample sizes table')
    size,count = struct.unpack_from('>II',data,sz.data+4)
    require(0<count<=LIMIT and sz.end-sz.data==12+(0 if size else count*4), 'Invalid sample sizes')
    sizes = [size]*count if size else [x[0] for x in struct.iter_unpack('>I',data[sz.data+12:sz.end])]
    require(all(sizes),'Empty sample')
    p,n = rows(data,ts,8)
    timing = list(struct.iter_unpack('>II',data[p:ts.end]))
    require(n and sum(c for c,_ in timing)==count and all(c and d for c,d in timing),'Invalid decode timing')
    if kind == b'soun':
        require(count>=5 and all(d==1024 for _,d in timing[:-1]) and
                (timing[-1][1]==1024 or timing[-1][0]==1 and timing[-1][1]<1024), 'Unsupported AAC tail timing')
    p,n = rows(data,sc,12)
    runs = list(struct.iter_unpack('>III',data[p:sc.end]))
    width = 8 if off.name==b'co64' else 4
    p,n = rows(data,off,width)
    require(runs and n and runs[0][0]==1 and runs[-1][0]<=n and
            all(k>0 and desc_index==1 and (not i or start>runs[i-1][0])
                for i,(start,k,desc_index) in enumerate(runs)), 'Invalid sample-to-chunk entries')
    chunks = []
    cursor = run = 0
    for i in range(n):
        if run+1<len(runs) and runs[run+1][0]==i+1:
            run+=1
        qty = runs[run][1]
        require(cursor+qty<=count, 'Chunk exceeds sample count')
        loc = number(data,p+i*width,width)
        length = sum(sizes[cursor:cursor+qty])
        require(any(m.data<=loc and loc+length<=m.end for m in mdats), 'Chunk outside mdat')
        chunks.append((loc,qty,length))
        cursor+=qty
    require(cursor==count,'Chunks do not cover all samples')
    return Track(kind,off,sc,sz,sizes,chunks,aac_index(data,entry) if kind==b'soun' else None)


def movie(data):
    top = list(boxes(data))
    moov = only(top,b'moov')
    ftyp = only(top,b'ftyp')
    require(top[0]==ftyp and ftyp.end-ftyp.data>=8 and (ftyp.end-ftyp.data)%4==0 and
            data[ftyp.data:ftyp.data+4].isalnum(), 'Invalid ftyp')
    mdats = [b for b in top if b.name==b'mdat']
    require(mdats and moov.end-moov.start<=128*1024**2,'Missing mdat or excessive moov size')
    for b in top:
        audit(data,b)
    tracks = [read_track(data,b,mdats) for b in children(data,moov) if b.name==b'trak']
    require(sum(t.kind==b'vide' for t in tracks)==1 and any(t.kind==b'soun' for t in tracks), 'Expected one AVC track and AAC audio')
    ranges = sorted((o,o+l) for t in tracks for o,_,l in t.chunks)
    require(all(a[1]<=b[0] for a,b in zip(ranges,ranges[1:])), 'Overlapping media chunks')
    return top,moov,ftyp,mdats,tracks


def update_comment(data, moov):
    udta = only(children(data,moov),b'udta',optional=True)
    user = children(data,udta) if udta else []
    meta = only(user,b'meta',optional=True)
    metadata = children(data,meta,4) if meta else []
    ilst = only(metadata,b'ilst',optional=True)
    entries = children(data,ilst) if ilst else []
    item = packed(b'\xa9cmt',packed(b'data',struct.pack('>II',1,0)+COMMENT.encode()))
    whole_list = packed(b'ilst',b''.join(raw(data,b) for b in entries if b.name!=b'\xa9cmt')+item)
    preserved = b''.join(raw(data,b) for b in metadata if b!=ilst)
    if not meta:
        preserved = packed(b'hdlr',bytes(8)+b'mdirappl'+bytes(9))
    new_meta = packed(b'meta',(data[meta.data:meta.data+4] if meta else bytes(4))+preserved+whole_list)
    return udta,packed(b'udta',b''.join(raw(data,b) for b in user if b!=meta)+new_meta)


def rewrite(data, out):
    top,moov,ftyp,mdats,tracks = movie(data)
    audio = next(t for t in tracks if t.kind==b'soun')
    payload = tail_payload(audio.rate_index)
    # Retain existing mdat payloads unmodified and redirect four sample entries
    # to a new chunk. All sample-index-based timing/groups remain valid.
    prefix_count = len(audio.sizes)-4
    todo = prefix_count
    retained = []
    for offset,count,_ in audio.chunks:
        keep = min(todo,count)
        if keep:
            retained.append((offset,keep))
        todo-=keep
    chunk_counts = [count for _,count in retained]+[4]
    new_runs = [(i+1,n,1) for i,n in enumerate(chunk_counts) if i==0 or chunk_counts[i-1]!=n]
    changes = {
        audio.runs_box.start:packed(b'stsc',struct.pack('>II',0,len(new_runs))+b''.join(struct.pack('>III',*r) for r in new_runs)),
        audio.sizes_box.start:packed(b'stsz',struct.pack('>III',0,0,len(audio.sizes))+b''.join(
            struct.pack('>I',n) for n in audio.sizes[:prefix_count]+[len(payload)]*4)),
    }
    udta,new_udta = update_comment(data,moov)
    if udta:
        changes[udta.start] = new_udta

    def rebuild(b):
        if b.start in changes:
            return changes[b.start]
        if b.name in (b'moov',b'trak',b'mdia',b'minf',b'stbl'):
            body = b''.join(rebuild(c) for c in children(data,b))
            return packed(b.name,body+(new_udta if b==moov and not udta else b''))
        return raw(data,b)

    def offset_table(values):
        return packed(b'co64',struct.pack('>II',0,len(values))+b''.join(struct.pack('>Q',v) for v in values))
    for t in tracks:
        changes[t.offsets_box.start]=offset_table([0]*(len(retained)+1 if t is audio else len(t.chunks)))
    placed = [b for b in top if b not in (ftyp,moov)]
    pos = ftyp.end+len(rebuild(moov))
    deltas = []
    for b in placed:
        length = b.end-b.data
        header = (8 if length+8<2**32 else 16) if b.zero else b.data-b.start
        if b in mdats:
            deltas.append((b.data,b.end,pos+header-b.data))
        pos+=header+length

    def translate(offset):
        return next(offset+delta for start,end,delta in deltas if start<=offset<end)
    for t in tracks:
        values = [translate(o) for o,*_ in (retained if t is audio else t.chunks)]
        if t is audio:
            values.append(pos+8)
        changes[t.offsets_box.start]=offset_table(values)
    out.write(raw(data,ftyp))
    out.write(rebuild(moov))
    for b in placed:
        view = memoryview(data)
        try:
            if b.zero:
                length=b.end-b.data
                out.write(struct.pack('>I4s',length+8,b.name) if length+8<2**32 else
                          struct.pack('>I4sQ',1,b.name,length+16))
            out.write(view[(b.data if b.zero else b.start):b.end])
        finally:
            view.release()
    out.write(packed(b'mdat',payload*4))
    return payload.hex()


def run(args):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    require(p.returncode==0 and not p.stderr, f'{args[0]} validation failed: {p.stderr.decode(errors="replace")[:500].strip()}')
    return p.stdout


def probe(file):
    return json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(file)]))


def packets(file, selector, audio=False):
    fields = 'pts,dts,duration' if audio else 'pts,dts,duration,data_hash'
    args = ['ffprobe','-v','error','-select_streams',selector,'-show_packets','-show_entries',
            f'packet={fields}','-of','csv=p=0']
    if not audio:
        args+=['-show_data_hash','SHA256']
    args.append(str(file))
    digest = hashlib.sha256()
    first=last=None
    count=0
    with tempfile.TemporaryFile() as err, subprocess.Popen(args,stdout=subprocess.PIPE,stderr=err) as p:
        for line in p.stdout:
            # Ignore side-data fields (AAC priming is additionally covered by unchanged edit/timing tables).
            timestamp = b','.join(line.strip().split(b',')[:3])
            if line.strip() and timestamp.strip(b','):
                digest.update(timestamp+b'\n' if audio else line)
                first = first or timestamp
                last = timestamp
                count+=1
        err.seek(0)
        require(p.wait()==0 and not err.read(1) and count>0,'Packet validation failed')
    return digest.hexdigest(),count,first.decode(),last.decode()


def check(source, target):
    before,after = probe(source),probe(target)
    require(after['format'].get('tags',{}).get('comment')==COMMENT, 'MP4 comment missing')
    def signature(meta):
        keys = ('codec_type','codec_name','profile','time_base','start_pts','duration_ts','nb_frames','sample_rate')
        return [tuple(t.get(k) for k in keys) for t in meta['streams']]
    require(signature(before)==signature(after), 'Stream signatures changed')
    mediainfo = json.loads(run(['mediainfo','--Output=JSON',str(target)]))['media']['track']
    require(sum(t.get('@type')=='Video' and t.get('Format')=='AVC' for t in mediainfo)==1
            and any(t.get('@type')=='Audio' and t.get('Format')=='AAC' for t in mediainfo), 'MediaInfo did not recognize AVC/AAC MP4')
    for t in ['v:0']+[f'a:{i}' for i in range(sum(s['codec_type']=='audio' for s in after['streams']))]:
        require(packets(source,t,t.startswith('a'))==packets(target,t,t.startswith('a')), f'Packet content/timing or count changed for {t}')
    def video_hash(file):
        return run(['ffmpeg','-nostdin','-v','error','-i',str(file),'-map','0:v:0','-c:v','copy',
                    '-bsf:v','h264_mp4toannexb','-f','hash','-hash','sha256','-']).decode().strip()
    digest = video_hash(source)
    require(digest==video_hash(target), 'AVC elementary stream differs')
    run(['ffmpeg','-nostdin','-xerror','-v','error','-i',str(target),'-map','0:v','-map','0:a','-f','null','-'])
    with open(target,'rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        _,moov,_,mdats,_ = movie(data)
        require(moov.start<mdats[0].start,'Output is not fast start')
    return digest


def patch(source,target):
    source,target = Path(source),Path(target)
    require(source.resolve()!=target.resolve(),'Input and output must differ')
    name = None
    try:
        with open(source,'rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
            with tempfile.NamedTemporaryFile(dir=target.parent,suffix='.mp4',delete=False) as out:
                name = out.name
                payload = rewrite(data,out)
        digest = check(source,name)
        os.replace(name,target)
        return {'validation':'passed','video_hash':digest,'pce_hex':payload}
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('input')
    cli.add_argument('output')
    args = cli.parse_args()
    try:
        print(json.dumps(patch(args.input,args.output)))
    except (OSError,ValueError,KeyError,struct.error) as e:
        cli.exit(1,f'Patch rejected: {e}\n')
