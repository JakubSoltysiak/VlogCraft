"""Synthetic controls for supplemental audio claims, independent of Windows capture."""
import csv
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from windows_audio_loopback_commands import (
    control_comparison, interval_clock, rapid_pause, rendered_adoption, request_evidence, seek_edge,
)
from windows_audio_loopback_signal import QPC_HZ, RATE, Recording


ONE_MS=RATE//1000
QPC_MS=QPC_HZ//1000
ORIGIN=8_000_000_000


def clock(ms):
    return ORIGIN+round(ms*QPC_MS)


def ownership(before,after,position,*,playing=False):
    return {'qpc_before':clock(before),'qpc_after':clock(after),
            'previous':{'playing':playing,'seconds':position,'pending':False},'next':{'playing':False}}


def reference():
    random=np.random.default_rng(16)
    return (random.integers(-3000,3000,5*RATE)/32768).astype(np.float32)


def fixture(folder, audio, *, preroll_step=0, step_at=100, sample_gap=0):
    integer=np.rint(audio*32768).astype('<i2')
    with wave.open(str(folder/'capture.wav'),'wb') as stream:
        stream.setparams((2,2,RATE,0,'NONE','not compressed'))
        stream.writeframes(np.column_stack((integer,-integer)).tobytes())
    with (folder/'packets.csv').open('w',newline='',encoding='utf-8') as stream:
        output=csv.writer(stream)
        output.writerow(('offset','frames','flags','device_position','qpc_100ns','received_qpc_100ns'))
        for ms in range(0,len(audio)//ONE_MS,10):
            step=preroll_step if ms>=step_at else 0
            offset=ms*ONE_MS+(sample_gap if ms>=step_at else 0)
            output.writerow((offset,10*ONE_MS,0,0,clock(ms+step),clock(ms+step+2)))
    return Recording(folder,'difference',1)


def strict_receipt(*, passed, valid, first, dropout=0):
    return {
        'passed':passed, 'capture_integrity':{'valid':valid,'clock_covers_interval':True,'packet_count':100},
        'first_verified_qpc_100ns':clock(first), 'matched_probes':70, 'total_probes':70,
        'matched_duration_seconds':.7,'longest_dropout_ms_at_hop_resolution':dropout,
        'longest_unresolved_ms_at_hop_resolution':0,'largest_measured_omission_ms':0,
        'largest_measured_repetition_ms':0,'max_fixed_alignment_residual_ms':0,
    }


class CommandAuditTests(unittest.TestCase):
    def test_preroll_clock_error_retains_strict_failure_without_claiming_corruption(self):
        mono=reference()
        interval={'start':ownership(30,36,0),'end':clock(900),'target_seconds':0}
        strict=strict_receipt(passed=False,valid=False,first=433)
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)
            recording=fixture(path,mono,preroll_step=170)
            evidence=interval_clock(recording,interval,strict)
            self.assertFalse(evidence['strict_passed'])
            self.assertFalse(evidence['strict_capture_clock_valid'])
            self.assertTrue(evidence['timestamp_errors_confined_to_preroll'])
            self.assertTrue(evidence['capture_sample_offsets_contiguous_in_interval'])
            self.assertEqual(evidence['clock_issues'][0]['error_ms'],170)
            self.assertEqual(evidence['programme_waveform'],'matched_without_detected_discontinuity')
            missing_samples=fixture(path,mono,preroll_step=170,sample_gap=3)
            gap=interval_clock(missing_samples,interval,strict)
            self.assertFalse(gap['timestamp_errors_confined_to_preroll'])
            self.assertFalse(gap['capture_sample_offsets_contiguous_in_interval'])
            relevant=fixture(path,mono,preroll_step=40,step_at=620)
            affected=interval_clock(relevant,interval,{**strict,'longest_dropout_ms_at_hop_resolution':50})
            self.assertFalse(affected['timestamp_errors_confined_to_preroll'])
            self.assertEqual(affected['programme_waveform'],'anomaly_observed')

    def test_old_position_tail_and_restart_wait_are_distinct(self):
        mono=reference()
        output=np.zeros(2*RATE,np.float32)
        output[:218*ONE_MS]=mono[RATE:RATE+218*ONE_MS]
        output[330*ONE_MS:850*ONE_MS]=mono[3*RATE:3*RATE+520*ONE_MS]
        interval={'start':ownership(100,105,1.10,playing=True),'end':clock(900),'target_seconds':3.0}
        strict=strict_receipt(passed=False,valid=True,first=335)
        with tempfile.TemporaryDirectory() as work:
            recording=fixture(Path(work),output)
            observed=seek_edge(recording,mono,interval,strict)
        self.assertGreaterEqual(observed['last_prior_position_audio_ms_after_reply'],109)
        self.assertLessEqual(observed['last_prior_position_audio_ms_after_reply'],113)
        self.assertGreater(observed['prior_position_ms_after_strict_grace'],0)
        self.assertTrue(observed['capture_clock_valid_at_edge'])
        self.assertIn('quiet_before_requested_programme',[run['kind'] for run in observed['edge_runs_ms_after_reply']])
        interval['target_seconds']=1.15
        self.assertIsNone(seek_edge(recording,mono,interval,strict))

    def test_intentional_pause_baseline_and_following_dropout(self):
        mono=reference()
        pause=ownership(100,105,1.0,playing=True)
        interval={'start':ownership(145,150,1.0),'end':clock(1200),'target_seconds':1.0}
        output=np.zeros(2*RATE,np.float32)
        output[:200*ONE_MS]=mono[800*ONE_MS:RATE]
        output[245*ONE_MS:]=mono[RATE:RATE+len(output)-245*ONE_MS]
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            first=rapid_pause(fixture(root,output),mono,mono,pause,interval)
            self.assertEqual(first['classification'],'intentional_pause_silence')
            self.assertEqual(first['observed_quiet_ms'],45)
            self.assertEqual(first['edge_sequence_jump_ms'],0)
            self.assertNotIn('repeated_programme',first)
            self.assertEqual(first['following_programme']['longest_dropout_ms'],0)
            output[750*ONE_MS:820*ONE_MS]=0
            second=rapid_pause(fixture(root,output),mono,mono,pause,interval)
            self.assertEqual(second['classification'],'intentional_pause_silence')
            self.assertEqual(second['following_programme']['waveform'],'anomaly_observed')
            self.assertGreaterEqual(second['following_programme']['longest_dropout_ms'],50)

    def test_overlapping_source_edges_verify_replayed_samples_away_from_quiet_boundaries(self):
        mono=reference()
        pause=ownership(100,105,1.0,playing=True)
        interval={'start':ownership(145,150,1.0),'end':clock(1200),'target_seconds':1.0}
        output=np.zeros(2*RATE,np.float32)
        output[:200*ONE_MS]=mono[800*ONE_MS:RATE]
        repeated_start=940*ONE_MS
        output[245*ONE_MS:]=mono[repeated_start:repeated_start+len(output)-245*ONE_MS]
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            exact=rapid_pause(fixture(root,output),mono,mono,pause,interval)
            self.assertEqual(exact['edge_sequence_jump_ms'],-60)
            self.assertEqual(exact['repeated_programme']['matched_window_ms'],50)
            self.assertEqual(exact['repeated_programme']['reference_window_ms'],[945,995])
            self.assertGreater(exact['repeated_programme']['capture_pair_correlation'],.99)
            output[145*ONE_MS:175*ONE_MS]=mono[1200*ONE_MS:1230*ONE_MS]
            corrupted=rapid_pause(fixture(root,output),mono,mono,pause,interval)
            self.assertEqual(corrupted['edge_sequence_jump_ms'],-60)
            self.assertNotIn('repeated_programme',corrupted)

    def test_direct_control_overlap_includes_command_brackets(self):
        editor={'capture_clock_valid':True,'last_audible_command_delay_bounds_ms':[114,121.355]}
        baseline={'capture_clock_valid':True,'audible_in_preceding_25_ms':25,
                  'last_audible_command_delay_bounds_ms':[107,114.343]}
        result=control_comparison(editor,[baseline])
        self.assertEqual(result['classification'],'editor_and_direct_control_timing_overlap')
        self.assertEqual(result['valid_controls'],1)
        baseline['last_audible_command_delay_bounds_ms']=[100,110]
        result=control_comparison(editor,[baseline])
        self.assertEqual(result['classification'],'editor_tail_after_observed_control_range')
        self.assertEqual(control_comparison(editor,[{**baseline,'capture_clock_valid':False}])['valid_controls'],0)

    def test_only_matching_foreground_range_or_native_pcm_request_counts(self):
        interval={'start':ownership(100,105,1),'end':clock(200),'target_seconds':1}
        requests=[
            {'phase':'request','path':'preview','qpc':clock(101),'payload':{'frame':30,'mode':'picture','foreground':True}},
            {'phase':'request','path':'preview','qpc':clock(111),'payload':{'frame':30,'mode':'start','foreground':True}},
            {'phase':'request','path':'native/audio?frame=30&generation=4','qpc':clock(107)},
            {'phase':'response','path':'native/audio?frame=30&generation=3','qpc':clock(140),'status':200},
            {'phase':'response','path':'native/audio?frame=30&generation=4','qpc':clock(170),'status':200},
        ]
        events={'route':{'name':'proxy','fps':30},'requests':requests}
        self.assertEqual(request_evidence(events,interval)['matching_composited_range_request_delay_bounds_ms'],[6,11])
        events['route']['name']='native'
        self.assertEqual(request_evidence(events,interval)['matching_pcm_response_header_delay_bounds_ms'],[65,70])

    def test_decoded_picture_observation_excludes_hidden_or_unrelated_ranges(self):
        start={**ownership(100,105,1),'browser_ms':20}
        interval={'start':start,'end':clock(310),'target_seconds':1}
        programme={'start':30,'end':62,'decoded_ready_state':2,'media_hidden':False,
                   'first_sample':48000,'last_sample':99200,'pcm':51200,'worker_stage_ms':{'audio':32}}
        rows=[
            {'browser_ms':55,'program':{**programme,'media_hidden':True}},
            {'browser_ms':75,'program':{**programme,'start':42}},
            {'browser_ms':95,'program':programme,'scheduled_audio':{'remaining_ms':1024}},
        ]
        picked=rendered_adoption({'route':{'name':'original','fps':30},'renderer_trace':rows},interval)
        self.assertEqual(picked['observed_browser_ms_after_command'],75)
        self.assertEqual(picked['estimated_sample_delay_after_reply_bounds_ms'],[70,75])
        self.assertEqual(picked['pcm_frames_in_buffer'],51200)
        self.assertEqual(picked['published_worker_stage_ms'],{'audio':32})


if __name__=='__main__':
    unittest.main()
