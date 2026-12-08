const gradeAxis = [0, .25, .5, .75, 1];
const gradeChannels = {master: '#eeeeee', red: '#ed8e8f', green: '#91d0ac', blue: '#91b9ed'};
const gradeBands = ['shadows', 'midtones', 'highlights'];
const gradePresets = ['neutral', 'warm', 'cool', 'vivid', 'cinematic', 'mono'];
const managedGradeInputs = [18, 100, 400];
const managedGradePeak = 1000;
const managedGradeSetup = 'Choose Managed SDR or HDR10 in Export → Color setup, or bypass the curve in Clip → Color grade.';
const gradeLabel = value => value[0].toUpperCase()+value.slice(1);
const gradeCache = new Map();
let gradeCacheOwner, gradeClipboard, activeGradeDialog;

function gradeValues(clip = {}) {
  const look = {};
  for (const key of [...Object.keys(gradeChannels), ...gradeBands]) {
    const values = clip.look?.[key];
    const identity = Object.hasOwn(gradeChannels, key) ? gradeAxis : [0, 0];
    if (values?.some((value, i) => value !== identity[i])) look[key] = values.slice();
  }
  const lutId = clip.lutId || null;
  return {grade: clip.grade || 'neutral', look, lutId, lutStrength: lutId ? clip.lutStrength ?? 1 : 1};
}

function gradeIsActive(grade) {
  return grade.grade !== 'neutral' || !!grade.lutId || Object.keys(grade.look).length > 0;
}

function managedGradeValues(clip = {}) {
  return {managedGrade: structuredClone(clip.managedGrade ?? {
    version: 1, enabled: false, luminanceCurveNits: managedGradeInputs,
  })};
}

function managedGradeValidation(outputs) {
  if (!Array.isArray(outputs) || outputs.length !== managedGradeInputs.length) return 'Enter three luminance outputs.';
  for (const [i, input] of managedGradeInputs.entries()) {
    const min = input/4, max = Math.min(input*4, managedGradePeak);
    const value = outputs[i];
    if (!Number.isFinite(value) || value < min || value > max) return `For ${input} cd/m², enter an output from ${min} to ${max} cd/m².`;
    if (i && value < outputs[i-1]) return 'Each output must be at least as high as the preceding output.';
  }
  return '';
}

function managedGradeActive(clip) {
  if (!Object.hasOwn(clip, 'managedGrade')) return false;
  const grade = clip.managedGrade;
  // Keep unsupported data out of any route that could display an ungraded image.
  if (grade?.version !== 1 || typeof grade.enabled !== 'boolean' || managedGradeValidation(grade.luminanceCurveNits)) return true;
  return grade.enabled && grade.luminanceCurveNits.some((value, i) => value !== managedGradeInputs[i]);
}

function hasManagedGrade(tracks) {
  return tracks.some(track => !track.hidden && track.clips.some(clip => managedGradeActive(clip) ||
    clip.kind === 'sequence' && hasManagedGrade(clip.children)));
}

function gradeOwner() {
  return {projectId: state?.projectId, epoch: recoveryEpoch};
}

function gradeOwnerMatches(owner) {
  return state?.projectId === owner.projectId && recoveryEpoch === owner.epoch;
}

function invalidateGradeSession() {
  gradeClipboard = null;
  gradeCache.clear();
  activeGradeDialog?.close();
}

function gradeTable(clip, player) {
  // Neutral video needs no lookup, even when a previous frame used a grade.
  if (!clip.lutId && (!clip.look || !Object.keys(clip.look).length)) {
    player.gradeLookup = null;
    return null;
  }
  const {look, lutId, lutStrength} = gradeValues(clip);
  const owner = gradeOwner();
  const ownerKey = JSON.stringify(owner);
  if (gradeCacheOwner !== ownerKey) {
    gradeCache.clear();
    gradeCacheOwner = ownerKey;
  }
  if (!lutId && !Object.keys(look).length) {
    player.gradeLookup = null;
    return null;
  }
  const key = JSON.stringify([ownerKey, lutId, lutStrength, look]);
  if (player.gradeLookup?.key === key) return player.gradeLookup;
  player.gradeLookup = null;
  let entry = gradeCache.get(key);
  if (entry?.status === 'ready') {
    gradeCache.delete(key);
    gradeCache.set(key, entry);
    return player.gradeLookup = entry.table;
  }
  if (entry?.status === 'pending' || (entry?.status === 'failed' && Date.now() < entry.retryAt)) return null;
  if (!entry && gradeCache.size >= 8) {
    const candidate = [...gradeCache].find(([, item]) => item.status !== 'pending');
    if (!candidate) return null;
    gradeCache.delete(candidate[0]);
  }
  const previouslyFailed = entry?.status === 'failed';
  entry = {status: 'pending'};
  gradeCache.set(key, entry);
  const owned = () => gradeCache.get(key) === entry && gradeOwnerMatches(owner);
  fetch('/api/grade/table', {
    method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({...owner, look, lutId, lutStrength}),
  }).then(async response => {
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      throw Error(error?.error || 'Could not load the color transform');
    }
    const n = Number(response.headers.get('X-Grid-Size'));
    const data = new Uint8Array(await response.arrayBuffer());
    if (!Number.isInteger(n) || n < 2 || n > 65 || data.length !== 3*n**3) throw Error('Invalid color transform response');
    if (!owned()) return;
    entry.status = 'ready';
    entry.table = {key, n, data};
    // Refresh live layers only. A table request must never launch a Reference render.
    if (playersStillUseInteractive()) {
      for (const {c} of getActiveClips()) {
        const live = activePlayers.get(c.id);
        if (live?.media) liveEffects(live, c);
      }
    }
  }).catch(error => {
    if (!owned()) return;
    entry.status = 'failed';
    entry.retryAt = Date.now()+1500;
    if (!previouslyFailed && playersStillUseInteractive()) toast(error.message, true);
  });
  return null;
}

function playersStillUseInteractive() {
  return $('playbackEngine').value === 'interactive' && !state.output.color;
}

function sampleLookup(data, i, table) {
  const {n, data:lut} = table;
  const r=data[i]*(n-1)/255,g=data[i+1]*(n-1)/255,b=data[i+2]*(n-1)/255;
  const x=Math.min(n-2,Math.floor(r)),y=Math.min(n-2,Math.floor(g)),z=Math.min(n-2,Math.floor(b));
  const tx=r-x,ty=g-y,tz=b-z,base=3*(x+n*(y+n*z));
  for(let c=0;c<3;c++){
    const k=base+c,s=3*n,v=3*n*n;
    const lo=((1-tx)*lut[k]+tx*lut[k+3])*(1-ty)+((1-tx)*lut[k+s]+tx*lut[k+s+3])*ty;
    const hi=((1-tx)*lut[k+v]+tx*lut[k+v+3])*(1-ty)+((1-tx)*lut[k+v+s]+tx*lut[k+v+s+3])*ty;
    data[i+c]=lo*(1-tz)+hi*tz;
  }
}

function gradeTargets(ids) {
  if (!ids.length) throw Error('Select video or photo clips on the timeline');
  return ids.map(id => {
    const track = state.tracks.find(track => track.clips.some(clip => clip.id === id));
    const clip = track?.clips.find(clip => clip.id === id);
    const asset = clip && assetById(clip.assetId);
    if (track?.type !== 'video' || !['video', 'image'].includes(clip.kind) || asset?.kind !== clip.kind) {
      throw Error('Select only media video or photo clips. Audio, titles, captions and nested sequences are ineligible.');
    }
    if (track.locked || clip.locked) throw Error('Unlock every selected clip and track first');
    return {clip, track, asset};
  });
}

function gradeOpenReason() {
  if (editingIds().length !== 1) return 'Select one video or photo clip';
  try { gradeTargets(editingIds()); return ''; }
  catch (error) { return error.message; }
}

function managedGradeReason({clip, asset = {}}) {
  if (!state.output.color) return managedGradeSetup;
  if (gradeIsActive(gradeValues(clip))) {
    const mode = state.output.color.output === 'hdr10' ? 'Managed HDR' : 'Managed SDR';
    return `${mode} requires clearing the existing creative grade on this clip. Creative presets, RGB curves, wheels and LUTs require legacy SDR.`;
  }
  if (clip.kind !== 'video') return 'Managed luminance curves support ordinary video clips with Rec.709 or PQ input.';
  const override = clip.inputColor;
  const profile = override?.profile;
  const rec709 = asset.colorPrimaries === 'bt709' && asset.colorTransfer === 'bt709' && asset.colorSpace === 'bt709';
  const pq = asset.colorPrimaries === 'bt2020' && asset.colorTransfer === 'smpte2084' && asset.colorSpace === 'bt2020nc';
  const supported = !profile || profile === 'source' ? rec709 || pq : ['rec709', 'pq2020'].includes(profile);
  if (!supported) {
    return 'Choose a supported Rec.709 or PQ interpretation in Technical input color.';
  }
  if ((!override?.range || override.range === 'auto') && !['tv', 'pc', 'limited', 'full'].includes(asset.colorRange)) {
    return 'Choose a source range in Technical input color.';
  }
  if (override?.pixelAspect !== 'square' && !['1:1', '1/1'].includes(asset.sampleAspectRatio)) {
    return 'Choose square pixels in Technical input color when appropriate for the source.';
  }
  return '';
}

function gradeClipboardArgs(operation) {
  const ids = editingIds();
  if (operation === 'copy' && ids.length !== 1) throw Error('Select one video or photo clip to copy its color grade');
  const targets = gradeTargets(ids);
  if (operation === 'paste' && (!gradeClipboard || !gradeOwnerMatches(gradeClipboard.owner))) {
    throw Error('Copy a color grade in this project first');
  }
  const managed = !!state.output.color;
  if (operation === 'paste' && managed !== Object.hasOwn(gradeClipboard.grade, 'managedGrade')) {
    throw Error('Copy a grade from a clip that uses the same legacy or managed color workflow.');
  }
  for (const target of targets) {
    const reason = managed ? managedGradeReason(target) : managedGradeActive(target.clip) ? managedGradeSetup : '';
    if (reason) throw Error(reason);
  }
  const grade = operation === 'paste' ? gradeClipboard.grade : (managed ? managedGradeValues : gradeValues)(targets[0].clip);
  if (grade.lutId && !Object.hasOwn(state.luts || {}, grade.lutId)) throw Error('The saved grade references a missing project LUT');
  return {ids, grade};
}

function gradeClipboardReason(operation) {
  try { gradeClipboardArgs(operation); return ''; }
  catch (error) { return error.message; }
}

function copyColorGrade() {
  try {
    const {grade} = gradeClipboardArgs('copy');
    gradeClipboard = {owner: gradeOwner(), grade};
    toast(grade.managedGrade ? 'Copied managed luminance curve.' : 'Copied creative preset, curves, wheels and project LUT with its strength.');
  } catch (error) { toast(error.message, true); }
}

async function gradeAtRevision(context) {
  const current = () => state === context.project && gradeOwnerMatches(context) && modified === context.revision;
  if (!current()) throw Error('The project changed. Try the grade operation again.');
  if (modified > persisted) await flushSave();
  if (!current()) throw Error('The project changed. Try the grade operation again.');
  if (persisted < context.revision) throw Error('Save the current project changes and try again.');
}

function gradeContext() {
  return {project: state, ...gradeOwner(), revision: modified};
}

async function commitColorGrade(ids, grade, stillSelected) {
  const context = gradeContext();
  const payload = {projectId: context.projectId, epoch: context.epoch, revision: context.revision, clipIds: ids, grade};
  await gradeAtRevision(context);
  if (!stillSelected()) throw Error('The clip selection changed. Try again.');
  await request('grade/check', 'POST', payload);
  if (state !== context.project || !gradeOwnerMatches(context) || modified !== context.revision || !stillSelected()) {
    throw Error('The project or clip selection changed. Try again.');
  }
  const targets = gradeTargets(ids);
  const readGrade = Object.hasOwn(grade, 'managedGrade') ? managedGradeValues : gradeValues;
  if (targets.every(({clip}) => JSON.stringify(readGrade(clip)) === JSON.stringify(readGrade(grade)))) return false;
  snapshot();
  for (const {clip} of targets) {
    if (grade.managedGrade) {
      clip.managedGrade = structuredClone(grade.managedGrade);
      continue;
    }
    clip.grade = grade.grade;
    clip.look = structuredClone(grade.look);
    clip.lutId = grade.lutId;
    if (grade.lutId) clip.lutStrength = grade.lutStrength;
    else delete clip.lutStrength;
  }
  save();
  redraw();
  return true;
}

async function pasteColorGrade() {
  try {
    const {ids, grade} = gradeClipboardArgs('paste');
    const copied = gradeClipboard;
    const sameSelection = () => copied === gradeClipboard && ids.length === editingIds().length && ids.every(id => chosenClip(id));
    const changed = await commitColorGrade(ids, grade, sameSelection);
    toast(changed ? `Pasted color grade to ${ids.length} ${ids.length === 1 ? 'clip' : 'clips'}. Other effects and audio were kept.` : 'The selected clips already have this color grade.');
  } catch (error) { toast(error.message, true); }
}

// Across dialog closures, keep one running render and only the most recent request.
function createGradePreviewQueue(render) {
  let running = false, queued, serial = 0;
  async function drain() {
    running = true;
    while (queued) {
      const job = queued;
      queued = null;
      const current = () => serial === job.serial && job.current();
      try {
        if (!current()) continue;
        const result = await render(job, current);
        if (current()) job.done(result);
      } catch (error) {
        if (current()) job.fail(error);
      }
    }
    running = false;
  }
  return {
    replace(job) {
      queued = {...job, serial: ++serial};
      if (!running) void drain();
    },
    clear() { ++serial; queued = null; },
  };
}

const gradePreviewQueue = createGradePreviewQueue(async ({context, payload}, current) => {
  await gradeAtRevision(context);
  if (!current()) return;
  const result = await request('grade/frame', 'POST', payload);
  if (!current()) return;
  if (result.projectId !== payload.projectId || result.revision !== payload.revision || result.frame !== payload.frame) {
    throw Error('The Reference frame no longer matches this project edit. Try again.');
  }
  const image = new Image();
  image.src = result.image;
  await image.decode();
  return image.src;
});

function gradePreviewLocation({track, clip, asset}, frame) {
  if (track.hidden) return {reason: 'This clip is on a hidden track. Show the track to audition its grade.'};
  if (asset.missing) return {reason: 'Relink this clip’s source to preview its grade.'};
  const first = frameIndex(clip.position), last = frameIndex(endOf(clip));
  if (last <= first) return {reason: 'This clip has no visible sequence frame.'};
  if (frame < first || frame >= last) {
    return {reason: 'The playhead is outside this clip.', jump: first+Math.floor((last-first-1)/2)};
  }
  return {reason: ''};
}

function gradeDialogContextChanged() {
  if (activeGradeDialog?.open) activeGradeDialog.checkContext();
}

function gradeDialog() {
  if (activeGradeDialog?.open) return;
  const reason = gradeOpenReason();
  if (reason) return toast(reason, true);
  const ids = editingIds();
  const target = gradeTargets(ids)[0];
  const opening = gradeContext();
  const saved = gradeValues(target.clip);
  const managed = !!state.output.color || managedGradeActive(target.clip);
  const blocked = managed ? managedGradeReason(target) : '';
  const origin = document.activeElement;
  const dlg = document.createElement('dialog');
  dlg.className = 'motion-dialog grading-dialog';
  dlg.id = 'colorGradeDialog';
  dlg.setAttribute('aria-labelledby', 'gradeTitle');
  const current = () => dlg.open && state === opening.project && gradeOwnerMatches(opening) &&
    opening.revision === modified && editingIds().length === 1 && chosenClip(ids[0]);
  dlg.checkContext = () => { if (!current()) dlg.close(); };
  dlg.onclose = () => {
    if (activeGradeDialog === dlg) {
      gradePreviewQueue.clear();
      activeGradeDialog = null;
      referenceChanged();
    }
    dlg.remove();
    if (origin?.isConnected && !activeGradeDialog?.open) origin.focus({preventScroll: true});
    else if (!activeGradeDialog?.open) $('gradeOpen')?.focus({preventScroll: true});
  };
  if (managed && blocked && (state.output.color && gradeIsActive(saved) || !Object.hasOwn(target.clip, 'managedGrade'))) {
    dlg.classList.add('grade-compatibility');
    dlg.innerHTML = `<h2 id="gradeTitle">Managed luminance curve</h2><p id="gradeCompatibility"></p>
      <p id="gradeExisting" class="grade-note" hidden>Clear the existing creative grade to use the managed compositor. Technical color and other effects are kept.</p>
      <p id="gradeCommitStatus" role="status"></p>
      <div class="property-actions"><button type="button" class="button secondary" id="gradeCancel" autofocus>Close</button>
      <button type="button" class="button secondary" id="gradeClear" hidden>Clear creative grade</button></div>`;
    document.body.append(dlg);
    $('gradeCompatibility').textContent = blocked;
    $('gradeCancel').onclick = () => dlg.close();
    const clear = $('gradeClear');
    clear.hidden = $('gradeExisting').hidden = !state.output.color || !gradeIsActive(saved);
    clear.onclick = async () => {
      clear.disabled = true;
      try {
        if (await commitColorGrade(ids, gradeValues(), current)) toast('Creative grade cleared.');
        dlg.close();
      } catch (error) {
        if (dlg.open) { $('gradeCommitStatus').textContent = error.message; clear.disabled = false; }
      }
    };
  } else if (managed) {
    setupManagedGradeEditor(dlg, target, blocked, current, ids);
  } else {
    setupGradeEditor(dlg, target, saved, current, ids);
  }
  if (isPlaying) stopPlayback();
  activeGradeDialog = dlg;
  dlg.showModal();
  referenceChanged();
}

function gradeAuditionMarkup(managed) {
  const monitor = managed ? ' · SDR tone-mapped monitor' : '';
  return `<section class="grade-monitor" aria-labelledby="gradeMonitorHeading">
    <h3 id="gradeMonitorHeading">Reference audition</h3>
    <p>Original media · export compositor · paused program frame${monitor}</p>
    <div class="grade-screen"><img id="gradePreviewImage" hidden alt=""></div>
    <div class="property-actions grade-preview-actions">
      <button type="button" class="button secondary" id="gradePreview">Preview draft</button>
      <button type="button" class="button secondary" id="gradeCompare" aria-pressed="false">Compare with saved</button>
      <button type="button" class="button secondary" id="gradeSeek" hidden>Go to clip frame</button>
    </div>
    <p id="gradePreviewStatus" role="status"></p>
    <p class="grade-note">The comparison changes only this clip’s grade. Both images include the program’s visible layers and effects.</p>
  </section>`;
}

function gradeFooterMarkup(reset) {
  return `<div class="grade-footer"><p id="gradeCommitStatus" role="status"></p><div class="property-actions">
    <button type="button" class="button secondary" id="gradeReset">${reset}</button>
    <button type="button" class="button secondary" id="gradeCancel">Cancel</button>
    <button type="button" class="button primary" id="gradeApply">Apply grade</button>
  </div></div>`;
}

function drawManagedGrade(canvas, outputs, enabled) {
  const ctx = canvas.getContext('2d');
  const left = 40, top = 27, plotWidth = canvas.width-56, plotHeight = canvas.height-70;
  const x = value => left+value/managedGradePeak*plotWidth;
  const y = value => top+(1-value/managedGradePeak)*plotHeight;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.font = '12px Segoe UI, sans-serif';
  ctx.fillStyle = '#b7b7b7';
  ctx.textAlign = 'left';
  ctx.fillText('Output (cd/m²)', left, 16);
  ctx.textAlign = 'center';
  ctx.fillText('Input (cd/m²)', left+plotWidth/2, canvas.height-5);
  ctx.strokeStyle = '#393939';
  ctx.lineWidth = 1;
  for (const tick of [0, 250, 500, 750, 1000]) {
    ctx.beginPath();
    ctx.moveTo(x(tick), y(0)); ctx.lineTo(x(tick), y(1000));
    ctx.moveTo(x(0), y(tick)); ctx.lineTo(x(1000), y(tick));
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.fillText(tick, x(tick), y(0)+15);
    ctx.textAlign = 'right';
    ctx.fillText(tick, x(0)-5, y(tick)+4);
  }
  ctx.strokeStyle = '#777777';
  ctx.setLineDash([4, 4]);
  ctx.beginPath(); ctx.moveTo(x(0), y(0)); ctx.lineTo(x(1000), y(1000)); ctx.stroke();
  ctx.setLineDash([]);
  if (managedGradeValidation(outputs)) return;
  const inputs = [0, ...managedGradeInputs, managedGradePeak];
  const knots = [0, ...outputs, managedGradePeak];
  ctx.strokeStyle = ctx.fillStyle = enabled ? '#d4bc98' : '#b7b7b7';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(x(0), y(0));
  for (let i=1; i<inputs.length; i++) ctx.lineTo(x(inputs[i]), y(knots[i]));
  ctx.stroke();
  for (const [i, input] of inputs.entries()) {
    ctx.beginPath(); ctx.arc(x(input), y(knots[i]), 3, 0, 2*Math.PI); ctx.fill();
  }
}

function setupManagedGradeEditor(dlg, target, blocked, current, ids) {
  dlg.innerHTML = `<h2 id="gradeTitle">Managed luminance curve</h2>
    <div class="grade-editor">
      <section class="grade-section managed-curve">
        <div class="property"><label class="managed-curve-enable"><input type="checkbox" id="managedCurveEnabled" autofocus> Enable managed curve</label></div>
        <canvas id="managedCurveGraph" width="420" height="230" role="img" aria-label="Managed luminance curve. Input and output axes in candelas per square metre."></canvas>
        <div class="property managed-curve-numbers" role="group" aria-label="Output luminance controls">
          ${managedGradeInputs.map(input => `<label for="managedCurve${input}">${input} cd/m² input
            <input id="managedCurve${input}" aria-label="Output at ${input} cd/m² input" aria-describedby="managedCurveHelp gradeCommitStatus"
              type="number" step="any" min="${input/4}" max="${Math.min(input*4, managedGradePeak)}" required></label>`).join('')}
        </div>
        <p id="managedCurveHelp" class="grade-note">Enter output values in cd/m² in ascending order. The curve keeps black fixed and leaves luminance at and above 1,000 cd/m² unchanged.</p>
      </section>
      ${gradeAuditionMarkup(true)}
    </div>${gradeFooterMarkup('Reset managed curve')}`;
  document.body.append(dlg);
  const saved = managedGradeValues(target.clip);
  const enable = $('managedCurveEnabled'), canvas = $('managedCurveGraph');
  const fields = managedGradeInputs.map(input => $(`managedCurve${input}`));
  const status = $('gradeCommitStatus');
  const values = () => fields.map(field => field.valueAsNumber);
  const readDraft = () => ({managedGrade: {version: 1, enabled: enable.checked, luminanceCurveNits: values()}});
  const validation = () => managedGradeValidation(values()) || (blocked && managedGradeActive(readDraft()) ? 'Bypass or reset the curve to apply this edit.' : '');
  const paint = () => {
    const outputs = values();
    for (const [i, field] of fields.entries()) {
      const value = outputs[i];
      field.setAttribute('aria-invalid', String(!Number.isFinite(value) || value < Number(field.min) ||
        value > Number(field.max) || (i > 0 && value < outputs[i-1])));
    }
    status.textContent = validation();
    drawManagedGrade(canvas, outputs, enable.checked);
  };
  const setValues = grade => {
    enable.checked = grade.enabled;
    grade.luminanceCurveNits.forEach((value, i) => { fields[i].value = value; });
    paint();
  };
  setValues(saved.managedGrade);
  const {clearDraftImage} = setupGradeAudition(dlg, target, current, ids, {
    saved, readDraft, blocked, invalid: () => !!validation(), reset: () => setValues(managedGradeValues().managedGrade),
  });
  const changed = () => { paint(); clearDraftImage(); };
  enable.onchange = changed;
  for (const field of fields) {
    field.oninput = changed;
    field.onkeydown = event => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      event.preventDefault();
      if (!Number.isFinite(field.valueAsNumber)) return;
      field.value = field.valueAsNumber+(event.key === 'ArrowUp' ? 1 : -1);
      changed();
    };
  }
}

function setupGradeEditor(dlg, target, saved, current, ids) {
  dlg.innerHTML = `<h2 id="gradeTitle">Color grade</h2>
    <div class="grade-editor">
      <div class="grade-controls">
        <div class="property grade-field"><label for="gradePreset">Creative preset</label>
          <select id="gradePreset" autofocus>${gradePresets.map(key => `<option value="${key}">${gradeLabel(key)}</option>`).join('')}</select></div>
        <section class="grade-section" aria-labelledby="gradeCurvesHeading">
          <h3 id="gradeCurvesHeading">Curves</h3>
          <div class="property grade-field"><label for="curveChannel">Channel</label>
            <select id="curveChannel">${Object.keys(gradeChannels).map(key => `<option value="${key}">${gradeLabel(key)}</option>`).join('')}</select></div>
          <canvas id="rgbCurve" width="260" height="160" title="Drag a point to change its output" aria-hidden="true"></canvas>
          <div class="property grade-numbers">
            <label>Point input<select id="curvePoint">${gradeAxis.map((x, i) => `<option value="${i}">${x.toFixed(2)}</option>`).join('')}</select></label>
            <label>Point output<input type="number" id="curveOutput" min="0" max="1" step="0.01" required></label>
          </div>
          <div class="property-actions grade-channel-actions"><p id="gradeCurveState"></p><button type="button" class="button secondary" id="gradeResetChannel">Reset channel</button></div>
        </section>
        <details class="grade-section" id="gradeWheels"><summary>Color balance wheels</summary>
          <div class="grade-wheels">
            ${gradeBands.map(band => `<fieldset><legend>${gradeLabel(band)}</legend><div class="color-wheel" data-band="${band}" aria-hidden="true"><i></i></div>
              <div class="property grade-numbers"><label>Red / Cyan<input id="grade-${band}-x" type="number" min="-1" max="1" step="0.01" required></label>
              <label>Green / Blue<input id="grade-${band}-y" type="number" min="-1" max="1" step="0.01" required></label></div></fieldset>`).join('')}
          </div>
          <p>Positive values shift toward red or green. Negative values shift toward cyan or blue.</p>
        </details>
        <section class="grade-section" aria-labelledby="gradeLutHeading"><h3 id="gradeLutHeading">SDR 3D LUT</h3>
          <div class="property grade-field"><label for="gradeLut">Project LUT</label><select id="gradeLut"></select></div>
          <div class="property grade-field"><label for="gradeLutStrength">LUT strength (%)</label>
            <div class="grade-strength"><input type="range" id="gradeLutStrength" min="0" max="100" step="1">
              <input aria-label="LUT strength (%)" type="number" id="gradeStrengthValue" min="0" max="100" step="1" required></div></div>
          <p id="gradeLutInfo"></p>
          <details id="gradeLibrary"><summary>Import a 3D .cube to the project library</summary>
            <p class="grade-note">Choose a 2–65 grid with a 0–1 input domain. Out-of-range output samples are embedded unchanged and clipped during SDR evaluation. Import embeds the LUT in this project. Select it above to use it on the clip.</p>
            <div class="property grade-import"><input type="file" id="importLut" accept=".cube" aria-label="Choose a 3D cube file">
              <button type="button" class="button secondary" id="gradeImport" disabled>Import LUT</button></div>
            <p id="gradeImportStatus" role="status"></p>
          </details>
        </section>
      </div>
      ${gradeAuditionMarkup(false)}
    </div>${gradeFooterMarkup('Reset creative grade')}`;
  document.body.append(dlg);
  const channel = $('curveChannel'), point = $('curvePoint'), output = $('curveOutput'), canvas = $('rgbCurve');
  const ctx = canvas.getContext('2d');
  const preset = $('gradePreset'), lut = $('gradeLut'), slider = $('gradeLutStrength'), strength = $('gradeStrengthValue');
  const commitStatus = $('gradeCommitStatus');
  const settings = {draft: structuredClone(saved)};
  const invalid = new Set();
  const {paintButtons, clearDraftImage} = setupGradeAudition(dlg, target, current, ids, {
    saved, readDraft: () => gradeValues(settings.draft), invalid: () => !!invalid.size,
    reset() { settings.draft = gradeValues(); paintSettings(); },
  });
  const isAllowedNumber = input => Number.isFinite(input.valueAsNumber) &&
    input.valueAsNumber >= Number(input.min) && input.valueAsNumber <= Number(input.max);
  function numberState(input, valid) {
    if (valid) invalid.delete(input);
    else invalid.add(input);
    input.setAttribute('aria-invalid', String(!valid));
    commitStatus.textContent = invalid.size ? 'Enter a value within the highlighted control’s range.' : '';
    paintButtons();
  }
  function editNumber(input, change) {
    input.oninput = () => {
      const valid = isAllowedNumber(input);
      numberState(input, valid);
      if (valid) change(input.valueAsNumber);
      clearDraftImage();
    };
  }
  function drawCurve(updateField = true) {
    const values = settings.draft.look[channel.value] || gradeAxis;
    ctx.fillStyle = '#0a0a0a';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.lineWidth = 1;
    ctx.strokeStyle = '#393939';
    ctx.beginPath();
    for (let i = 0; i < 5; i++) {
      ctx.moveTo(6+i*62, 5); ctx.lineTo(6+i*62, 155);
      ctx.moveTo(6, 5+i*37.5); ctx.lineTo(254, 5+i*37.5);
    }
    ctx.stroke();
    ctx.strokeStyle = gradeChannels[channel.value];
    ctx.beginPath();
    values.forEach((value, i) => i ? ctx.lineTo(6+i*62, 155-value*150) : ctx.moveTo(6, 155-value*150));
    ctx.stroke();
    values.forEach((value, i) => {
      ctx.beginPath();
      ctx.fillStyle = i === Number(point.value) ? '#fff' : gradeChannels[channel.value];
      ctx.arc(6+i*62, 155-value*150, i === Number(point.value) ? 5 : 3.5, 0, 2*Math.PI);
      ctx.fill();
    });
    $('gradeCurveState').textContent = settings.draft.look[channel.value] ? 'Adjusted' : 'Identity';
    if (updateField) { output.value = values[Number(point.value)]; numberState(output, true); }
  }
  function changeCurve(value, paintField) {
    const values = (settings.draft.look[channel.value] || gradeAxis).slice();
    values[Number(point.value)] = value;
    if (values.every((v, i) => v === gradeAxis[i])) delete settings.draft.look[channel.value];
    else settings.draft.look[channel.value] = values;
    drawCurve(paintField);
  }
  channel.onchange = point.onchange = () => drawCurve();
  editNumber(output, value => changeCurve(value, false));
  $('gradeResetChannel').onclick = () => {
    delete settings.draft.look[channel.value];
    drawCurve();
    clearDraftImage();
  };
  gradeDrag(canvas, (event, rect, down) => {
    if (down) point.value = String(clamp(Math.round(((event.clientX-rect.left)/rect.width*260-6)/62), 0, 4));
    changeCurve(round(clamp((155-160*(event.clientY-rect.top)/rect.height)/150, 0, 1)), true);
    clearDraftImage();
  });

  const drawWheels = [];
  for (const band of gradeBands) {
    const disc = dlg.querySelector(`[data-band="${band}"]`), dot = disc.firstElementChild;
    const fields = [$(`grade-${band}-x`), $(`grade-${band}-y`)];
    function paintWheel(updateFields) {
      const [x, y] = settings.draft.look[band] || [0, 0];
      const scale = 48/Math.max(1, Math.hypot(x, y));
      dot.style.left = `${50+scale*x}%`;
      dot.style.top = `${50+scale*y}%`;
      if (updateFields) fields.forEach((input, i) => { input.value = i ? y : x; numberState(input, true); });
    }
    function changeWheel(values, updateFields) {
      if (values.every(v => v === 0)) delete settings.draft.look[band];
      else settings.draft.look[band] = values;
      paintWheel(updateFields);
    }
    for (const [i, input] of fields.entries()) editNumber(input, value => {
      const values = (settings.draft.look[band] || [0, 0]).slice();
      values[i] = value;
      changeWheel(values, false);
    });
    gradeDrag(disc, (event, rect) => {
      const x = 2*(event.clientX-rect.left)/rect.width-1, y = 2*(event.clientY-rect.top)/rect.height-1;
      const r = Math.max(1, Math.hypot(x, y));
      changeWheel([round(x/r), round(y/r)], true);
      clearDraftImage();
    });
    drawWheels.push(() => paintWheel(true));
  }

  function lutDetails() {
    const {lutId, lutStrength} = settings.draft;
    const entry = state.luts?.[lutId];
    const percent = Number((lutStrength*100).toPrecision(12));
    slider.disabled = strength.disabled = !entry;
    slider.value = percent;
    $('gradeLutInfo').textContent = entry ? `${entry.name} · ${entry.size}³ grid · ${percent}% strength` : lutId ? 'This LUT is missing. Remove it or choose an embedded LUT.' : 'No LUT applied.';
    return percent;
  }
  dlg.refreshLuts = () => {
    const {lutId} = settings.draft;
    lut.replaceChildren(new Option('None', ''), ...Object.entries(state.luts || {}).map(([id, entry]) => new Option(entry.name, id)));
    if (lutId && !Object.hasOwn(state.luts || {}, lutId)) lut.add(new Option('Missing LUT', lutId));
    lut.value = lutId || '';
    strength.value = lutDetails();
    numberState(strength, true);
  };
  lut.onchange = () => {
    settings.draft.lutId = lut.value || null;
    if (!lut.value) settings.draft.lutStrength = 1;
    strength.value = lutDetails();
    numberState(strength, true);
    clearDraftImage();
  };
  slider.oninput = () => {
    settings.draft.lutStrength = slider.valueAsNumber/100;
    strength.value = lutDetails();
    numberState(strength, true);
    clearDraftImage();
  };
  editNumber(strength, value => { settings.draft.lutStrength = value/100; lutDetails(); });
  preset.onchange = () => { settings.draft.grade = preset.value; clearDraftImage(); };
  const fileInput = $('importLut'), importButton = $('gradeImport'), importStatus = $('gradeImportStatus');
  fileInput.onchange = () => { importButton.disabled = !fileInput.files.length; importStatus.textContent = ''; };
  importButton.onclick = async () => {
    const file = fileInput.files[0];
    if (!file) return;
    const owner = gradeOwner();
    fileInput.disabled = importButton.disabled = true;
    importStatus.textContent = 'Importing LUT…';
    try {
      if (file.size > 40*1024**2) throw Error('Choose a .cube file under 40 MiB containing a 2–65-point 3D grid.');
      const text = await file.text();
      if (!current()) return;
      const result = await request('lut/import', 'POST', {...owner, name: file.name, text});
      if (!gradeOwnerMatches(owner)) return;
      state.luts ??= {};
      state.luts[result.id] = {name: result.name, size: result.size};
      if (dlg.open) {
        fileInput.value = '';
        importStatus.textContent = `Imported ${result.name}. Choose it from Project LUT to apply it to this clip.`;
      }
      activeGradeDialog?.refreshLuts?.();
    } catch (error) {
      if (dlg.open) importStatus.textContent = error.message;
    } finally {
      fileInput.disabled = false;
      importButton.disabled = !fileInput.files.length;
    }
  };

  function paintSettings() {
    preset.value = settings.draft.grade;
    dlg.refreshLuts();
    drawCurve();
    drawWheels.forEach(draw => draw());
  }
  paintSettings();
}

function setupGradeAudition(dlg, target, current, ids, {saved, readDraft, reset, invalid, blocked = ''}) {
  const image = $('gradePreviewImage'), previewButton = $('gradePreview'), compare = $('gradeCompare'), seekButton = $('gradeSeek');
  const status = $('gradePreviewStatus'), commitStatus = $('gradeCommitStatus'), apply = $('gradeApply');
  const images = {};
  const locate = frame => blocked ? {reason: blocked} : gradePreviewLocation(target, frame);
  let frame = frameIndex(playhead), location = locate(frame), compareSaved = false, applying = false;

  const paintButtons = () => {
    apply.disabled = applying || invalid();
    previewButton.disabled = !!location.reason || invalid();
    compare.disabled = !!location.reason;
    seekButton.hidden = location.jump === undefined;
    compare.setAttribute('aria-pressed', String(compareSaved));
  };
  const setStatus = message => {
    image.hidden = true;
    image.removeAttribute('src');
    status.textContent = message;
    paintButtons();
  };
  const clearDraftImage = () => {
    delete images.draft;
    if (!compareSaved) {
      gradePreviewQueue.clear();
      setStatus(location.reason || 'Choose Preview draft to render the current settings.');
    }
    paintButtons();
  };

  function showPreview(mode, source) {
    image.src = source;
    image.hidden = false;
    const name = mode === 'saved' ? 'Saved grade' : 'Draft grade';
    image.alt = `${name} Reference frame`;
    status.textContent = `${name} · ${timecode(atFrame(frame))}`;
  }
  function preview(showSaved) {
    compareSaved = showSaved;
    paintButtons();
    if (location.reason || (!showSaved && invalid())) {
      gradePreviewQueue.clear();
      setStatus(location.reason || 'Finish entering the draft values to preview them.');
      return;
    }
    const mode = showSaved ? 'saved' : 'draft';
    if (images[mode]) {
      gradePreviewQueue.clear();
      showPreview(mode, images[mode]);
      return;
    }
    setStatus(showSaved ? 'Rendering saved grade…' : 'Rendering draft…');
    const context = gradeContext();
    const payload = {projectId: context.projectId, epoch: context.epoch, revision: context.revision,
      clipId: target.clip.id, frame, grade: showSaved ? saved : readDraft()};
    gradePreviewQueue.replace({context, payload,
      current: () => current() && payload.frame === frameIndex(playhead) && compareSaved === showSaved,
      done: source => { images[mode] = source; showPreview(mode, source); },
      fail: error => setStatus(`Reference audition failed. ${error.message}`),
    });
  }
  const checkSelection = dlg.checkContext;
  dlg.checkContext = () => {
    checkSelection();
    if (!dlg.open) return;
    const now = frameIndex(playhead);
    if (now === frame) return;
    frame = now;
    location = locate(frame);
    delete images.draft;
    delete images.saved;
    compareSaved = false;
    gradePreviewQueue.clear();
    setStatus(location.reason || 'Choose Preview draft to render this frame.');
  };
  previewButton.onclick = () => preview(false);
  compare.onclick = () => preview(!compareSaved);
  seekButton.onclick = () => { seek(atFrame(location.jump)); preview(false); };
  $('gradeCancel').onclick = () => dlg.close();
  $('gradeReset').onclick = () => { reset(); clearDraftImage(); };
  apply.onclick = async () => {
    if (invalid() || applying) return;
    applying = true;
    paintButtons();
    commitStatus.textContent = 'Checking color grade…';
    try {
      const draft = readDraft();
      const stillCurrent = () => current() && !invalid() && JSON.stringify(readDraft()) === JSON.stringify(draft);
      await commitColorGrade(ids, draft, stillCurrent);
      dlg.close();
    } catch (error) {
      if (dlg.open) commitStatus.textContent = error.message;
    } finally {
      applying = false;
      paintButtons();
    }
  };
  setStatus(location.reason || 'Choose Preview draft to render the current settings.');
  return {paintButtons, clearDraftImage};
}

function gradeDrag(control, update) {
  let pointer, rect;
  control.onpointerdown = event => {
    if (event.button !== 0 || pointer !== undefined) return;
    pointer = event.pointerId;
    rect = control.getBoundingClientRect();
    control.setPointerCapture(pointer);
    update(event, rect, true);
  };
  control.onpointermove = event => { if (pointer === event.pointerId) update(event, rect, false); };
  control.onpointerup = control.onpointercancel = control.onlostpointercapture = event => {
    if (pointer === event.pointerId) pointer = undefined;
  };
}

function drawScopes(image){
  const canvas=$('scopeCanvas');if(canvas.hidden)return;
  const ctx=canvas.getContext('2d'),scratch=document.createElement('canvas');
  scratch.width=192;scratch.height=108;const sampler=scratch.getContext('2d',{willReadFrequently:true});
  sampler.drawImage(image,0,0,192,108);const data=sampler.getImageData(0,0,192,108).data;
  const w=canvas.width,h=canvas.height,mode=$('scopeChoice').value;
  ctx.fillStyle='#0a0a0a';ctx.fillRect(0,0,w,h);const hist=new Uint32Array(256);
  ctx.fillStyle='#88cfad55';
  for(let p=0;p<data.length;p+=4){const r=data[p],g=data[p+1],b=data[p+2],y=.2126*r+.7152*g+.0722*b;hist[Math.round(y)]++;
    if(mode==='waveform')ctx.fillRect((p/4%192)/192*w,h-1-y/255*(h-1),1,1);
    else if(mode==='vectorscope')ctx.fillRect(w/2+(b-y)*.5389/255*h,h/2-(r-y)*.635/255*h,1,1);
  }
  if(mode==='histogram'){const max=Math.max(...hist);ctx.fillStyle='#8ad5b6';hist.forEach((v,i)=>ctx.fillRect(i*w/256,h-h*v/max,w/256,h*v/max));}
  ctx.strokeStyle='rgba(255,255,255,.25)';ctx.beginPath();
  if(mode==='vectorscope'){ctx.moveTo(w/2,0);ctx.lineTo(w/2,h);ctx.moveTo(w/2-h/2,h/2);ctx.lineTo(w/2+h/2,h/2);}
  else{for(const k of [.25,.5,.75]){ctx.moveTo(0,h*k);ctx.lineTo(w,h*k);}}ctx.stroke();
}
