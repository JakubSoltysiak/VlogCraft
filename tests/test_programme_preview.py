"""Lifetime, admission and exact half-open slices of the interactive final-PCM cache."""
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mastering_dsp import AdmissionError
from programme_preview import ProgrammePreview


class FinalPcmTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cache=ProgrammePreview();self.cancelled=False;self.refuse_after=None
        self.calls=[]
        self.patches=[patch('programme_preview.dsp.bounds',return_value=9*48000),
                      patch('programme_preview.dsp.command',side_effect=self.command)]
        for p in self.patches:p.start();self.addCleanup(p.stop)

    def command(self,state,first,last,scratch,**kwargs):
        self.calls.append((first,last))
        if self.refuse_after is not None and last>self.refuse_after:
            raise AdmissionError('unsupported subsequent overlap')
        return first,last,scratch

    def send(self,cmd,work):
        first,last,scratch=cmd
        with wave.open(str(scratch),'wb') as f:
            f.setparams((2,2,48000,0,'NONE',''))
            f.writeframes(struct.pack('<hh',first%30000,1)*(last-first))

    def write(self,key,a,b,runner=None):
        target=self.root/'exact.wav'
        self.cache.write(key,{},a,b,target,self.root,runner or self.send,lambda:self.cancelled,None)
        with wave.open(str(target)) as f:return f.readframes(f.getnframes())

    def test_future_refusal_does_not_change_requested_admission(self):
        self.refuse_after=4000
        data=self.write('p',100,3500)
        self.assertEqual(len(data),4*3400)
        self.assertEqual(self.calls,[(100,384100),(100,3500)])
        self.assertEqual(self.write('p',130,151),data[120:204])
        with self.assertRaises(AdmissionError):self.write('p',4001,4040)
        self.assertFalse(any(k[1]==4001 for k in self.cache.blocks))

    def test_cancelled_render_is_never_reused_and_memory_is_bounded(self):
        def stop(cmd,cwd):self.send(cmd,cwd);self.cancelled=True
        with self.assertRaisesRegex(RuntimeError,'cancelled'):self.write('x',1,20,stop)
        self.assertFalse(self.cache.blocks)
        self.cancelled=False
        for i in range(10):self.write(str(i),1,20)
        self.assertEqual(len(self.cache.blocks),8)
        self.assertLessEqual(sum(map(len,self.cache.blocks.values())),8*8*48000*4)
        self.assertFalse((self.root/'monitor-programme-window.wav').exists())
