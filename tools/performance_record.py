"""Bind sanitized local performance evidence to the exact relevant source tree."""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES=sorted({str(p.relative_to(ROOT)).replace('\\','/') for p in ROOT.glob('*.py')} |
 {str(p.relative_to(ROOT)).replace('\\','/') for p in (ROOT/'web').iterdir() if p.suffix in ('.js','.html','.css')} |
 {str(p.relative_to(ROOT)).replace('\\','/') for p in (ROOT/'native').iterdir() if p.suffix in ('.cpp','.h')} |
 {'packaging/requirements.txt','packaging/requirements-runtime.txt','packaging/build_windows.py','web/branding/manifest.json'})

PROTOCOL_FILES=(
 '.gitattributes',
 'benchmarks/phase3b_late_gap.py','benchmarks/windows/late-picture-trace.patch',
 'benchmarks/phase3b_incident_history.py','benchmarks/windows/incident-history.patch',
 'benchmarks/windows_response_events.py','tests/test_desktop_recovery.py','tests/recovery_background.py',
 'tests/test_webview_response_adapter.py','tests/verify_bundle.py',
 'benchmarks/windows/camera-transfer-check.cpp',
 'experiments/render_phase2/camera_transfer.h',
 'benchmarks/windows/late-present-summary.patch',
 'tests/test_phase3b_late_gap.py','benchmarks/windows_preview_resources.py','benchmarks/windows_worker_handles.py',
 'benchmarks/phase3a_checkpoint_job.py','tests/test_checkpoint_export.py','tests/test_export_publication.py',
 'tests/test_owned_export_process.py','tests/test_shutdown_ownership.py','tests/windows_development_install.py',
 'tests/test_phase3a_checkpoint_job.py','tests/windows_checkpoint_editor.py',
 'benchmarks/convergence.py','benchmarks/export_child_memory.py','tests/windows_visibility_owner.py','tests/windows_native_edit_resume.py',
 'tests/windows_recovery_startup.py','tests/recovery.test.js','tests/windows_export_pressure.py','tests/windows_native_start_ownership.py',
 'tests/native_clock.test.js','tests/test_pcm_disconnect.py','tests/test_native_lifecycle.py','tests/test_export_child_lifetime.py','tests/test_preview_cache_faults.py',
 'benchmarks/consistency.py','benchmarks/native_playback.py','benchmarks/windows_session.py',
 'benchmarks/windows_transport_starts.py',
 'benchmarks/window_geometry.py','benchmarks/window_visibility.py','benchmarks/runtime_trace.py',
 'benchmarks/performance_suite.py','benchmarks/performance_gate.py',
 'benchmarks/conditions.py','benchmarks/resource_history.py','benchmarks/generate_media.py',
 'benchmarks/session_memory.py','benchmarks/observer_memory.py','benchmarks/memory_metrics.py',
 'benchmarks/export_preservation.py','benchmarks/engine_profile.py','benchmarks/multicore_export.py',
 'benchmarks/camera_playback.py','benchmarks/camera_recovery.py','benchmarks/checkpoint_profile.py',
 'benchmarks/owned_process.py','benchmarks/run_qa.py','benchmarks/qa_progress.py','tests/qa_guard/sitecustomize.py',
 'benchmarks/detached_editing.py','benchmarks/graphics_diagnostics.py','benchmarks/observation_window.py',
 'benchmarks/root_cause_probe.py','benchmarks/flight_recorder.js',
 'benchmarks/allocation_summary.py','benchmarks/stabilization_evidence.py',
 'benchmarks/color_qualification.py','tests/test_hdr_color.py',
 'benchmarks/color_native_preview.py','tests/windows_color.py',
 'benchmarks/color_uhd.py',
 'benchmarks/mixed_still_export.py','tests/test_export_workflow.py','tests/windows_export_workflow.py',
 'benchmarks/hdr10plus_source_index.py','tests/test_hdr10plus_index.py',
 'tests/windows_timeline_editing.py',
 'benchmarks/compare_hdr10plus_bits.py','tests/test_hdr10plus_export.py','tests/windows_hdr10plus.py',
 'tests/windows_motion.py','tests/motion_presets.test.js',
 'tests/windows_library.py','tests/windows_icons.py',
 'benchmarks/studio355_live_flight.py',
 'tests/test_hdr10plus_authoring.py','tests/test_hdr10plus_master.py',
 'tests/windows_hdr10plus_master.py','tests/windows_hdr_profiles.py',
 'benchmarks/hdr10plus_camera_analysis.py',
 'tests/test_hdr_editing.py',
 'tests/test_timeline_transitions.py','tests/windows_hdr_editing.py',
 'tests/test_export_scratch.py','benchmarks/studio357_hdr_sequence.py',
 'benchmarks/profile_hdr_render.py','benchmarks/profile_preview_proxy.py',
 'tests/test_hdr_render_reuse.py',
 'tests/performance.py','tests/gpu_metrics.py',
 'benchmarks/phase2b_live.py','benchmarks/phase2b_conversion.py','benchmarks/phase2b_project_export.py',
 'benchmarks/phase2c_author.py','benchmarks/profile_phase2c_author.py','benchmarks/compare_phase2c_author.py',
 'benchmarks/check_phase2c_stats.py','benchmarks/phase2c_diagnostics.py','benchmarks/qualify_phase2c_project.py',
 'benchmarks/phase2d_project_export.py','tests/test_native_project_render.py','tests/windows_native_project_export.py',
 'benchmarks/check_phase2d_preview.py','benchmarks/check_phase2d_source_clock.py',
 'benchmarks/resume_phase2d_reference.py',
 'benchmarks/phase3b_scrub.py','benchmarks/native_seek.py','benchmarks/program_seek.py',
 'benchmarks/phase3b_handoff_evidence.py','tests/windows_phase3b_handoff.py','tests/test_phase3b_handoff_evidence.py',
 'benchmarks/phase3b_stall_campaign.py','benchmarks/phase3b_stall_evidence.py','benchmarks/phase3b_gpu_events.py',
 'benchmarks/phase3b_editing_qualification.py','tests/native_stall_watch.cpp',
 'tests/test_native_stall_watch.py','tests/test_phase3b_stall_evidence.py','tests/test_phase3b_stall_campaign.py',
 'tests/test_phase3b_gpu_events.py','benchmarks/phase3b_copy_timing.py','tests/test_phase3b_copy_timing.py',
 'benchmarks/phase3b_broadcast_fences.py','benchmarks/phase3b_broadcast_capture.py','tests/test_phase3b_broadcast_fences.py',
 'benchmarks/phase3b_ordinary_evidence.py','tests/test_phase3b_ordinary_evidence.py','benchmarks/windows/ordinary-picture-trace.patch',
 'benchmarks/windows/warm-rewind-picture.patch','benchmarks/windows/warm_rewind_check.py','tests/native_warm_rewind.cpp',
 'benchmarks/windows/decoder-scheduler.wprp','benchmarks/windows/collect-decoder-scheduler.ps1',
 'benchmarks/windows/decoder-buffer-probe.cpp','benchmarks/windows/calibrate_decoder_buffer.py','tests/test_decoder_buffer_calibration.py',
 'benchmarks/windows/decoder-array-sharing.cpp',
 'benchmarks/windows/completed-picture.cpp','benchmarks/windows/handoff-pixels.h','benchmarks/windows/completed_picture_probe.py',
 'tests/native_picture_handoff.py','tests/native_handoff_scheduler.cpp',
 'tests/native_refill_liveness.cpp','tests/test_native_refill_liveness.py',
 'benchmarks/phase3b_completion.py','tests/test_native_completion_trace.py',
 'benchmarks/phase3b_mixed_preview.py','benchmarks/profile_preview_proxy.py','tests/native_source_timebase.py','tests/native_source_rewind.py',
 'benchmarks/phase3a_camera_range.py','benchmarks/phase3a_segment_assembly.py','benchmarks/phase3a_indexed_seek.py',
 'benchmarks/profile_camera_encoder.py','benchmarks/phase3a_encoder_matrix.py','tests/test_camera_raster.py',
 'benchmarks/phase3a_mixed_project.py','benchmarks/phase3a_mixed_reference.py','benchmarks/phase3a_raster_throughput.py',
 'benchmarks/phase3a_segment_resume.py','tests/test_mixed_export.py','tests/test_export_still_hold.py','tests/test_segment_resume.py',
 'benchmarks/phase3a_segment_provider.py','benchmarks/phase3a_mixed_range.py','tests/test_mixed_range.py',
 'benchmarks/phase3a_original_audio.py','tests/test_original_timeline_audio.py',
 'benchmarks/phase3a_original_project.py','benchmarks/phase3a_mixed_join.py','tests/test_original_project_plan.py',
 'benchmarks/phase3a_quality_context.py','tests/test_phase3a_quality_context.py','benchmarks/phase3a_quality_join.py','tests/test_phase3a_quality_join.py',
 'tests/windows_monitor_paths.py','tests/test_proxy_clock.py',
 'tests/test_mixed_continuous.py','tests/test_mixed_reference_quality.py','tests/test_mixed_project_delivery.py','tests/test_still_icc.py',
 'tests/test_native_source_seek.py','tests/test_export_jobs.py','tests/test_segment_assembly.py',
 'benchmarks/phase3a_encoder_probe.py','benchmarks/phase3a_first_project.py',
 'tests/test_phase3a_export.py','tests/windows_phase3a_export.py',
 'tests/verify_bundle.py','tools/setup_architecture_lab.py',
 'benchmarks/render_phase2.py','benchmarks/render_phase2_stream.py','benchmarks/render_phase2_export.py',
 'experiments/render_phase2/composite.h','experiments/render_phase2/d3d_composite.h',
 'experiments/render_phase2/hardware_inputs.h','experiments/render_phase2/hdr_statistics.cpp',
 'experiments/render_phase2/main.cpp','experiments/render_phase2/normalize_surface.h',
 'experiments/render_phase2/pq_shader.h','tests/test_phase2b_export.py')

def fingerprint(files=None):
 h=hashlib.sha256()
 for name in sorted(FILES if files is None else files):
  data=(ROOT/name).read_bytes().replace(b'\r\n',b'\n');h.update(name.encode()+b'\0'+data+b'\0')
 return h.hexdigest()
def check_history(current, historical):
 # These two bindings identify the implementation and observer used for the latest qualification.
 # The archive independently checks the original bindings against its own source.
 for field, value in historical.items():
  if field in ('source_fingerprint','benchmark_protocol_fingerprint'):
   continue
  if field=='measurement_files' and all(current.get(field,{}).get(k)==v for k,v in value.items()):
   continue
  if field not in current or current[field] != value:
   raise ValueError(f'Historical performance evidence changed in field {field!r}')

def main():
 p=argparse.ArgumentParser();p.add_argument('record',type=Path);p.add_argument('--stamp',action='store_true')
 p.add_argument('--historical-record',type=Path,help='Preserve prior measurements and failures in a continued record')
 a=p.parse_args()
 data=json.loads(a.record.read_text('utf8'))
 if a.historical_record:
  check_history(data,json.loads(a.historical_record.read_text('utf8')))
 for name,expected in data.get('measurement_files',{}).items():
  if fingerprint([name])!=expected:
   raise ValueError(f'Performance measurement file differs from its recorded evidence: {name}')
 if a.stamp:
  data['source_fingerprint']=fingerprint();data['fingerprint_method']='SHA256 sorted relevant relative path + NUL + LF-normalized source + NUL'
  data['benchmark_protocol_fingerprint']=fingerprint(PROTOCOL_FILES)
  data['benchmark_protocol_fingerprint_method']='SHA256 sorted benchmark driver/observer relative path + NUL + LF-normalized source + NUL'
  a.record.write_text(json.dumps(data,indent=2)+'\n',encoding='utf8')
 else:
  assert data.get('source_fingerprint')==fingerprint(),'Performance evidence does not match the relevant source tree; run the impacted performance profile and update the record'
  assert data.get('benchmark_protocol_fingerprint')==fingerprint(PROTOCOL_FILES),'Performance evidence does not match the benchmark protocol; qualify the changed driver/observer and update the record'
  print(json.dumps({'performance_record_matches_source':True,'performance_record_matches_protocol':True,'qualification':data.get('qualification','partial')}))
if __name__=='__main__':main()
