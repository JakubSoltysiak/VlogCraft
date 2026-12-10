import copy
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image
import grade_presets
import hdr_render
import managed_grade
import managed_selective as selective
import shot_statistics
import timing
from test_managed_grade_render import filter_float, unpack_float, FPS, WIDTH, HEIGHT, working_frames, project, run
from test_still_icc import matrix_profile, P3_PRIMARIES
from server import probe


def grade(values=None,flags=None,keys=None):
    return {'version':3,'luminanceCurveNits':[18,100,400],'rgbCurves':{},'lut':None,'enabled':True,
            'selective':{'values':values or {},'flags':flags or {},'keys':keys or {}}}


class SelectiveGradeTests(unittest.TestCase):
    def test_signed_extended_wheels_combined_qualifier_and_ellipse_preserve_alpha(self):
        rows,cols=10,24
        rgb=np.random.default_rng(42).uniform(-.3,1.8,(rows,cols,4)).astype('f4')
        rgb[0,0]=[-.0001,18.,-3.,0.]
        rgb[0,1]=[0.,0.,0.,1.]
        spec=grade({'global_r':.1,'shadows_r':-.25,'midtones_b':.75,'highlights_r':.3,
                    'localEV':.85,'strength':.7,'yLo':.25,'yHi':.9,'ySoft':.15,'rbLo':-.2,
                    'rbHi':.35,'rbSoft':.24,'cx':.57,'cy':.41,'rx':.41,'ry':.3,'feather':.35},
                   {'local':True,'ellipse':True,'qualifier':True,'invert':True})['selective']
        got=unpack_float(filter_float(rgb,selective.graph(spec,'0',alpha=True),'gbrapf32le'),cols,rows,4)[0]
        expected=rgb.astype(float)
        for j in range(rows):
            for i in range(cols):
                r,g,b=expected[j,i,:3]
                y=.2627*r+.678*g+.0593*b
                q=lambda v,l,h,s:np.clip(min((v-l+s)/s,(h+s-v)/s),0,1)
                distance=np.linalg.norm([((i+.5)/cols-.57)/.41,((j+.5)/rows-.41)/.3])
                mask=np.clip((1-distance)/.35,0,1)*q(y,.25,.9,.15)*q(r-b,-.2,.35,.24)
                x=min(1,abs(y))
                ev=np.array([.1-.25*(1-x)**2+.3*x*x,0,.75*2*x*(1-x)])+.85*.7*(1-mask)
                expected[j,i,:3]*=2**ev
        limit=2e-6+3e-6*np.abs(expected)
        ratio=np.max(np.abs(got-expected)/limit)
        print(f'selective float maximum error {np.abs(got-expected).max():.9g}, {ratio:.6f} times limit')
        self.assertLessEqual(ratio,1)
        np.testing.assert_array_equal(got[:,:,3].view('u4'),rgb[:,:,3].view('u4'))
        clean=grade({'global_r':.25})['selective']
        other=unpack_float(filter_float(rgb,selective.graph(clean,'0',alpha=True),'gbrapf32le'),cols,rows,4)[0]
        np.testing.assert_array_equal(other[:,:,1:],rgb[:,:,1:])

    def test_animated_p3_transparent_still_evaluates_same_source_time_across_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/'chart.png'
            pixels=np.zeros((HEIGHT,WIDTH,4),dtype='u1')
            pixels[4:,4:-8]=[130,46,99,150];pixels[12:,18:-12]=[120,80,40,255]
            Image.fromarray(pixels).save(path,icc_profile=matrix_profile(P3_PRIMARIES))
            asset=dict(id='photo',kind='image',name='chart.png',path=str(path),**probe(path))
            state=project([asset])
            c=state['tracks'][0]['clips'][0]
            c.update(start=.125,end=1,speed=1.5,position=2/FPS)
            base=working_frames(state,root,'baseline',2,3)[0]
            c['managedGrade']=grade(keys={'global_r':[[15000,0],[45000,1],[75000,-.5]]})
            frames=working_frames(state,root,'graded',2,8)
            split=working_frames(state,root,'joined',5,8)
            np.testing.assert_array_equal(split,frames[3:])
            stops=np.interp(15000+np.arange(6)*7500,[15000,45000,75000],[0,1,-.5])
            expected=np.repeat(base[None,:,:,:].astype(float),6,axis=0)
            expected[:,:,:,0]*=np.exp2(stops)[:,None,None]
            np.testing.assert_allclose(frames,expected,rtol=3e-4,atol=2.5e-5)
            np.testing.assert_array_equal(frames[:,:,0],np.zeros_like(frames[:,:,0]))
            print('six P3 transparency/animation frames, max working error',np.abs(frames-expected).max())

    def test_shot_statistics_use_linear_channels_and_reject_dark_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);w,h=16,8;raw=root/'patch.f32'
            gain=np.array([.5,1.75,1.25]);target=np.array([.4,.15,1.6])
            def measure(v):
                data=np.broadcast_to(v[[1,2,0],None,None],(3,h,w)).astype('<f4')
                data[:,:,:2]=0
                data.tofile(raw);return np.array(shot_statistics.summarize(raw,{'width':w,'height':h})['median'])
            a,b=measure(target*gain),measure(target)
            delta=np.log2(a/b)
            np.testing.assert_allclose(target*2**delta,target*gain,rtol=1e-6)
            with self.assertRaisesRegex(ValueError,'lit pixels'):measure(np.zeros(3))

    def test_selective_key_clock_survives_transition_handles_and_nested_offsets(self):
        from test_managed_grade_render import source_asset,decoded_input
        from server import default_clip
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            lc,rc=(500,459,512),(641,512,578)
            left,right=source_asset(root,'left',lc),source_asset(root,'right',rc)
            state=project([left]);state['assets'].append(right)
            outgoing=state['tracks'][0]['clips'][0]
            outgoing.update(id='l',end=6/FPS,managedGrade=grade(keys={'global_r':[[0,0],[40000,1]]}))
            incoming=default_clip(right,6/FPS)
            incoming.update(id='r',start=4/FPS,end=10/FPS,managedGrade=grade({'global_b':-.5}),
                            transitionIn={'kind':'dissolve','from':'l','frames':4})
            state['tracks'][0]['clips'].append(incoming)
            expected=[]
            for f in range(4,8):
                a=decoded_input(lc,hdr=True)*np.array([2**(f/8),1,1])
                b=decoded_input(rc,hdr=True)*np.array([1,1,2**-.5])
                w=(f-4)/3;expected.append((1-w)*a+w*b)
            flat=working_frames(state,root,'dissolve',4,8)
            np.testing.assert_allclose(flat[:,35,63],expected,atol=2.5e-5,rtol=3e-4)
            state['tracks']=[{'id':'outer','type':'video','clips':[{'id':'nest','kind':'sequence','position':2/FPS,'children':state['tracks']}]}]
            # Two independent render calls cut the nested dissolve in half.
            a=working_frames(state,root,'nestedA',6,8);b=working_frames(state,root,'nestedB',8,10)
            np.testing.assert_array_equal(np.concatenate([a,b]),flat)

    def test_validation_presets_and_fractional_clock(self):
        data=grade({'global_g':-.2},keys={'strength':[[100,0],[200,1]]})
        self.assertEqual(managed_grade.validate(data),data)
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);grade_presets.save(p,'Evening',data,{})
            with self.assertRaises(ValueError):grade_presets.save(p,'EVENING',data,{})
            result=grade_presets.read(p,'Evening');grade_presets.remove(p,'Evening')
            self.assertEqual(result['grade'],data);self.assertEqual(grade_presets.names(p),[])
        for bad in ([[3,1],[2,1]],[[2,float('nan')]],[[1,5]]):
            with self.assertRaises(ValueError):managed_grade.validate(grade(keys={'global_r':bad}))
        rate=Fraction(30000,1001);clip={'position':float(5/rate),'start':.125,'speed':1.5}
        self.assertEqual(selective.source_clock(clip,9,rate),'(39024.0+N*6006.0)')
