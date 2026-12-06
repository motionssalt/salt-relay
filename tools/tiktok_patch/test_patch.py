import io
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import patch as m


class ParserTests(unittest.TestCase):
    def test_extended_and_zero_sizes(self):
        data = struct.pack('>I4sQ',1,b'free',17)+b'x'+struct.pack('>I4s',0,b'junk')+b'y'
        first,last = m.boxes(data)
        self.assertEqual(data[first.data:first.end],b'x')
        self.assertTrue(last.zero)
        self.assertEqual(data[last.data:last.end],b'y')

    def test_bad_sizes(self):
        for data in (b'\0'*7, struct.pack('>I4s',1,b'free'), struct.pack('>I4sQ',1,b'free',15),
                     struct.pack('>I4s',9,b'free')):
            with self.subTest(data=data),self.assertRaises(ValueError):
                list(m.boxes(data))

    def test_unsupported_boxes(self):
        for name in (b'moof',b'mfra',b'sidx',b'ssix',b'pssh',b'sinf',b'schm',b'tenc',b'enca',b'encv'):
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'Unsupported'):
                list(m.boxes(m.packed(name,b'')))
        nested = m.packed(b'moov', m.packed(b'trak',m.packed(b'sinf',b'')))
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            m.audit(nested,next(m.boxes(nested)))

    def test_payload(self):
        self.assertEqual(m.tail_payload(3).hex(),'a09800400128006400000350000038')


class RewriteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.input = cls.base/'input.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=60:d=0.5',
                        '-f','lavfi','-i','sine=r=48000:d=0.5','-ac','2','-c:v','libx264','-c:a','aac',
                        str(cls.input)],check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_tail_moov_and_multiple_mdat(self):
        data = self.input.read_bytes()+m.packed(b'junk',b'preserve')
        out = io.BytesIO()
        m.rewrite(data,out)
        result = out.getvalue()
        _,moov,_,mdat,tracks = m.movie(result)
        self.assertTrue(moov.start<mdat[0].start)
        self.assertEqual(m.raw(result,mdat[0]),m.raw(data,m.movie(data)[3][0]))
        self.assertIn(m.packed(b'junk',b'preserve'),result)
        _,audio = tracks
        original = m.movie(data)[4][1]
        self.assertEqual(audio.sizes[:-4],original.sizes[:-4])
        self.assertEqual(len(audio.sizes),len(original.sizes))
        self.assertEqual(audio.chunks[-1],(mdat[-1].data,4,len(m.tail_payload(3))*4))
        self.assertEqual(result[mdat[-1].data:mdat[-1].end],m.tail_payload(3)*4)
        candidate = self.base/'candidate.mp4'
        candidate.write_bytes(result)
        self.assertEqual(m.probe(candidate)['format']['tags']['comment'],m.COMMENT)
        self.assertEqual(m.packets(self.input,'v:0'),m.packets(candidate,'v:0'))
        self.assertEqual(m.packets(self.input,'a:0',True),m.packets(candidate,'a:0',True))
        # Decode separately from automatic layout negotiation. This is diagnostic
        # only; it must not replace the strict production validation.
        m.run(['ffmpeg','-v','error','-xerror','-i',str(candidate),'-af','channelmap=map=0|1:channel_layout=stereo','-f','null','-'])

    def test_rejects_a_real_fragmented_mp4(self):
        dest = self.base/"fragmented.mp4"
        subprocess.run(["ffmpeg","-v","error","-i",str(self.input),"-c","copy",
                        "-movflags","+frag_keyframe+empty_moov",str(dest)],check=True)
        with self.assertRaisesRegex(ValueError,"Unsupported MP4 box"):
            m.patch(dest,self.base/"fragmented-output.mp4")

    def test_rejected_output_not_promoted(self):
        dest = self.base/'not-promoted.mp4'
        dest.write_bytes(b'existing output')
        try:
            result = m.patch(self.input,dest)
        except ValueError as err:
            if os.getenv('EXPECT_LFE_REJECTION')=='1':
                self.assertIn('LFE+LFE2',str(err))
            self.assertEqual(dest.read_bytes(),b'existing output')
        else:
            self.assertNotEqual(os.getenv('EXPECT_LFE_REJECTION'),'1')
            self.assertEqual(result['validation'],'passed')


if __name__=='__main__':
    unittest.main()
