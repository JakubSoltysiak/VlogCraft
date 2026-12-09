"""Verify the display-linear result against independent forward camera encodings."""
import math, subprocess, unittest
import numpy as np
import color_management as color
import hdr_layers, managed_grade_routes, preview_dependencies
from test_hdr_color import project
from test_managed_grade_render import unpack_float


def samsung_signal(x):
    return (.258984868*math.log10(x+.0003645)+.720504856 if x>=.01 else
            -.20942*math.log10(.016904-x)-.24597)


def inverse_forward(signal, fn, lo, hi):
    for _ in range(60):
        mid=(lo+hi)/2
        if fn(mid)<signal:lo=mid
        else:hi=mid
    return (hi+lo)/2


def reference(encoded, profile, white):
    # Invert the normative FORWARD functions, independent of production's piecewise inverse.
    if profile==color.SAMSUNG_LOG:
        # The rounded published coefficients place the root for exact code 0
        # at -0.0500028, slightly below the nominal -0.05 scene endpoint.
        # Solve the continuous segment over a bracket containing its root.
        return np.array([-.05 if x<0 else inverse_forward(min(1,x),samsung_signal,-.051,16) for x in encoded])*white/100
    a=.17883277;b=1-4*a;c=.5-a*math.log(4*a)
    def forward(x):
        return math.sqrt(3*x) if x<=1/12 else a*math.log(12*x-b)+c
    scene=np.array([inverse_forward(np.clip(x,0,1),forward,0,1) for x in encoded])
    return 10*scene*(scene @ [.2627,.678,.0593])**.2


class CameraInterpretationTests(unittest.TestCase):
    def test_paper_forward_anchor_codes(self):
        for reflectance, code in [(0,128),(.01,211),(.18,540),(.90,725),(12,1023)]:
            self.assertEqual(round(samsung_signal(reflectance)*1023),code)
        # 75% HLG neutral signal is about 203 cd/m² on the 1000-nit reference display.
        self.assertAlmostEqual(reference([.75]*3,color.HLG_REFERENCE,100)[0]*100,203,delta=1)

    def test_yuv_to_display_linear_profiles_and_ranges(self):
        for profile in color.CAMERA_PROFILES:
            for rng in ('limited','full'):
                y0,ys,cs=(64,876,896) if rng=='limited' else (0,1023,1023)
                # Foot/headroom, grey ramp, saturated low and high values, mixed channels.
                codes=[(x,512,512) for x in np.linspace(0,1023,64).round().astype(int)]
                codes+=[(y,cb,cr) for y in (70,155,512,850,951) for cb,cr in ((36,600),(700,800),(570,300),(520,710))]
                samples=np.array(codes,dtype='<u2')
                data=np.tile(samples.T[:,None,:],(1,4,1)).tobytes()
                graph=hdr_layers.camera_linear(profile,rng,203)
                cmd=['ffmpeg','-nostdin','-v','error','-noauto_conversion_filters','-filter_threads','1','-f','rawvideo','-pix_fmt','yuv444p10le','-s',f'{len(codes)}x4','-i','pipe:0','-vf',graph,'-frames:v','1','-threads','1','-pix_fmt','gbrpf32le','-f','rawvideo','pipe:1']
                job=subprocess.run(cmd,input=data,capture_output=True)
                self.assertEqual(job.returncode,0,job.stderr.decode(errors='replace'))
                got=unpack_float(job.stdout,len(codes),4)[0,1]
                want=[]
                for y,cb,cr in codes:
                    y=(y-y0)/ys; cb=(cb-512)/cs; cr=(cr-512)/cs
                    red=y+2*(1-.2627)*cr; blue=y+2*(1-.0593)*cb
                    green=(y-.2627*red-.0593*blue)/.678
                    want.append(reference([red,green,blue],profile,203))
                err=np.abs(got-want)
                print(profile,rng,'abs max working units',err.max(),flush=True)
                np.testing.assert_allclose(got,want,rtol=4e-6,atol=2e-6)

    def test_explicit_only_identity_and_admission(self):
        asset=dict(id='camera',name='chart',kind='video',path='chart.mkv',duration=1,width=128,height=72,
                   sampleAspectRatio='1:1',rotation=0,hasAudio=False,colorPrimaries='bt2020',
                   colorTransfer='arib-std-b67',colorSpace='bt2020nc',colorRange='tv')
        state=project([asset]);clip=state['tracks'][0]['clips'][0]
        with self.assertRaisesRegex(ValueError,'HLG'):color.interpretation(asset,clip)
        keys=set()
        for profile in color.CAMERA_PROFILES:
            clip['inputColor']={'profile':profile,'range':'auto'}
            self.assertEqual(color.interpretation(asset,clip)[-2:],('limited',profile))
            with self.assertRaisesRegex(ValueError,'camera input'):managed_grade_routes.refuse(state,'Native')
            with self.assertRaisesRegex(ValueError,'cannot apply'):managed_grade_routes.check_delivery(state,{'checkpointExport':True},False)
            self.assertTrue(managed_grade_routes.check_delivery(state,{},False))
            keys.add(preview_dependencies.project(state,0,1,128)[0])
        self.assertEqual(len(keys),2)
