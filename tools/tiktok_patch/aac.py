"""AAC helpers: AudioSpecificConfig / esds parsing and the in-band two-LFE Program Config Element block.

Written from ISO/IEC 14496-3 (raw_data_block, program_config_element, single_channel_element). Standard library only.
"""
import re
import struct
from mp4box import UnsupportedError

SAMPLE_RATES = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350]

# Element instance tags of the two LFE elements announced by the PCE.
LFE_TAGS = (2, 5)
ID_SCE, ID_CPE, ID_CCE, ID_LFE, ID_DSE, ID_PCE, ID_FIL, ID_END = range(8)


class BitWriter(object):
    def __init__(self):
        self.bits = []

    def put(self, value, n):
        if value < 0 or value >= (1 << n):
            raise ValueError('value %d does not fit in %d bits' % (value, n))
        for i in range(n - 1, -1, -1):
            self.bits.append((value >> i) & 1)

    def align(self):
        while len(self.bits) % 8:
            self.bits.append(0)

    def tobytes(self):
        self.align()
        out = bytearray()
        for i in range(0, len(self.bits), 8):
            b = 0
            for bit in self.bits[i:i + 8]:
                b = (b << 1) | bit
            out.append(b)
        return bytes(out)


def build_pce_block(sf_index):
    """One AAC raw_data_block: PCE (2 LFE, nothing else) + two empty LFE elements + ID_END, byte padded."""
    if not 0 <= sf_index < len(SAMPLE_RATES):
        raise ValueError('bad sampling frequency index')
    w = BitWriter()
    # program_config_element
    w.put(ID_PCE, 3)
    w.put(0, 4)            # element_instance_tag
    w.put(1, 2)            # object_type: AAC LC (profile - 1)
    w.put(sf_index, 4)     # sampling_frequency_index
    w.put(0, 4)            # num_front_channel_elements
    w.put(0, 4)            # num_side_channel_elements
    w.put(0, 4)            # num_back_channel_elements
    w.put(2, 2)            # num_lfe_channel_elements
    w.put(0, 3)            # num_assoc_data_elements
    w.put(0, 4)            # num_valid_cc_elements
    w.put(0, 1)            # mono_mixdown_present
    w.put(0, 1)            # stereo_mixdown_present
    w.put(0, 1)            # matrix_mixdown_idx_present
    for tag in LFE_TAGS:   # lfe_element_tag_select
        w.put(tag, 4)
    w.align()              # byte_alignment()
    w.put(0, 8)            # comment_field_bytes
    # two silent LFE single_channel_elements
    for tag in LFE_TAGS:
        w.put(ID_LFE, 3)
        w.put(tag, 4)      # element_instance_tag
        w.put(0, 8)        # global_gain
        w.put(0, 1)        # ics_reserved_bit
        w.put(0, 2)        # window_sequence: ONLY_LONG_SEQUENCE
        w.put(0, 1)        # window_shape
        w.put(0, 6)        # max_sfb = 0: no scale factor bands, so no section / scalefactor / spectral data
        w.put(0, 1)        # predictor_data_present
        w.put(0, 1)        # pulse_data_present
        w.put(0, 1)        # tns_data_present
        w.put(0, 1)        # gain_control_data_present
    w.put(ID_END, 3)
    return w.tobytes()


def read_descriptor(buf, pos, end):
    """MPEG-4 descriptor header: tag + 1..4 length bytes (7 bits each). Returns (tag, body_start, body_end)."""
    if pos >= end:
        raise UnsupportedError('truncated esds descriptor')
    tag = buf[pos]
    pos += 1
    length = 0
    for _ in range(4):
        if pos >= end:
            raise UnsupportedError('truncated esds descriptor length')
        b = buf[pos]
        pos += 1
        length = (length << 7) | (b & 0x7F)
        if not b & 0x80:
            if pos + length > end:
                raise UnsupportedError('esds descriptor length exceeds its parent')
            return tag, pos, pos + length
    raise UnsupportedError('esds descriptor length too long')


def parse_esds(payload):
    """Return the AudioSpecificConfig bytes of an esds box payload, accepting only the plain case."""
    if len(payload) < 4 or payload[0:4] != b'\x00\x00\x00\x00':
        raise UnsupportedError('unexpected esds version/flags')
    tag, s, e = read_descriptor(payload, 4, len(payload))
    if tag != 3:
        raise UnsupportedError('esds: expected ES descriptor')
    if e - s < 3 or payload[s + 2] != 0:
        raise UnsupportedError('esds: stream dependence / URL / OCR flags are not supported')
    pos, asc = s + 3, []
    while pos < e:
        t, bs, be = read_descriptor(payload, pos, e)
        if t == 4:
            if be - bs < 13 or payload[bs] != 0x40:
                raise UnsupportedError('esds: object type is not MPEG-4 audio')
            p = bs + 13
            while p < be:
                t2, b2s, b2e = read_descriptor(payload, p, be)
                if t2 == 5:
                    asc.append(bytes(payload[b2s:b2e]))
                p = b2e
        pos = be
    if len(asc) != 1:
        raise UnsupportedError('esds: expected exactly one AudioSpecificConfig')
    return asc[0]


def parse_asc_lc(asc):
    """Accept only a plain AAC-LC mono/stereo config with 1024-sample frames. Returns (sf_index, channels).

    The 2-byte form is accepted, and so is the same 2 bytes followed by the explicit signalling that says
    "no SBR" (sync extension 0x2B7, extension object type 5, sbrPresentFlag 0, zero padding), which recent
    FFmpeg builds write. Real SBR/PS, explicit sample rates and 960-sample frames are rejected."""
    if len(asc) < 2:
        raise UnsupportedError('AudioSpecificConfig is too short')
    v = (asc[0] << 8) | asc[1]
    aot = v >> 11
    sfi = (v >> 7) & 0xF
    chan = (v >> 3) & 0xF
    frame_len_flag = (v >> 2) & 1
    core = (v >> 1) & 1
    ext = v & 1
    if aot != 2:
        raise UnsupportedError('audio object type %d is not AAC-LC' % aot)
    if sfi >= len(SAMPLE_RATES):
        raise UnsupportedError('unsupported sampling frequency index %d' % sfi)
    if chan not in (1, 2):
        raise UnsupportedError('only mono or stereo AAC is supported (channel config %d)' % chan)
    if frame_len_flag or core or ext:
        raise UnsupportedError('AAC config uses 960-sample frames, a core coder or extensions')
    if len(asc) > 2:
        tail = ''.join(format(b, '08b') for b in asc[2:])
        if not re.match(r'^01010110111001010*$', tail):
            raise UnsupportedError('AudioSpecificConfig carries an extension other than "SBR not present"')
    return sfi, chan


def looks_like_pce_block(sample):
    """True if an AAC raw block starts with a PCE (3-bit id 5)."""
    return len(sample) > 0 and (sample[0] >> 5) == ID_PCE
