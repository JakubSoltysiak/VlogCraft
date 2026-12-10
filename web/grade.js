const gradeAxis = [0, .25, .5, .75, 1];
const gradeChannels = {master: '#eeeeee', red: '#ed8e8f', green: '#91d0ac', blue: '#91b9ed'};
const gradeBands = ['shadows', 'midtones', 'highlights'];
const gradePresets = ['neutral', 'warm', 'cool', 'vivid', 'cinematic', 'mono'];
const managedGradeInputs = [18, 100, 400];
const managedGradePeak = 1000;
const managedLutInterpretation = 'linear-rec2020-1000-v1';
const managedGradeSetup = 'Choose Managed SDR or HDR10 in Export → Color setup, or bypass the grade in Clip → Color grade.';
const managedCurveLabels = {luminance: 'Luminance', master: 'Master RGB', red: 'Red', green: 'Green', blue: 'Blue'};
const gradeLabel = value => value[0].toUpperCase()+value.slice(1);
const gradeCache = new Map();
let gradeCacheOwner, gradeClipboard, activeGradeDialog, retainedManagedDraft;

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
  if (!Array.isArray(outputs) || outputs.length !== managedGradeInputs.length) return 'Enter three curve outputs.';
  for (const [i, input] of managedGradeInputs.entries()) {
    const min = input/4, max = Math.min(input*4, managedGradePeak);
    const value = outputs[i];
    if (!Number.isFinite(value) || value < min || value > max) return `For ${input} cd/m², enter an output from ${min} to ${max} cd/m².`;
    if (i && value < outputs[i-1]) return 'Each output must be at least as high as the preceding output.';
  }
  return '';
}

function managedCurveActive(outputs) {
  return outputs.some((value, i) => value !== managedGradeInputs[i]);
}

function managedGradeSettingsError(grade) {
  if (![1, 2, 3].includes(grade?.version)) return 'Unsupported managed color grade version.';
  const keys = grade.version === 1 ? ['version', 'enabled', 'luminanceCurveNits'] :
    ['version', 'enabled', 'luminanceCurveNits', 'rgbCurves', 'lut'];
  if(grade.version===3){
    keys.push('selective');
    if(!grade.selective?.values||!grade.selective.keys||!grade.selective.flags)return 'Invalid selective grade settings.';
  }
  if (typeof grade.enabled !== 'boolean' || Object.keys(grade).length !== keys.length ||
      keys.some(key => !Object.hasOwn(grade, key))) return 'Invalid managed color grade settings.';
  if (managedGradeValidation(grade.luminanceCurveNits)) return 'Invalid managed luminance curve.';
  if (grade.version === 1) return '';
  if (!grade.rgbCurves || typeof grade.rgbCurves !== 'object' || Array.isArray(grade.rgbCurves) ||
      Object.entries(grade.rgbCurves).some(([channel, outputs]) =>
        !Object.hasOwn(gradeChannels, channel) || managedGradeValidation(outputs))) return 'Invalid managed RGB curves.';
  if (grade.lut === null) return '';
  const lut = grade.lut;
  if (lut?.interpretation !== managedLutInterpretation) return 'Unsupported managed LUT interpretation.';
  if (Object.keys(lut).length !== 4 || typeof lut.id !== 'string' || !/^[0-9a-f]{64}$/.test(lut.id) ||
      typeof lut.enabled !== 'boolean' || !Number.isFinite(lut.strength) || lut.strength < 0 || lut.strength > 1) {
    return 'Invalid managed LUT settings.';
  }
  return '';
}

function managedLutDependencyError(grade, library) {
  return grade.lut && !Object.hasOwn(library || {}, grade.lut.id)
    ? 'The managed grade references a missing project LUT. Import it again or remove the assignment.' : '';
}

function managedGradeActive(clip) {
  if (!Object.hasOwn(clip, 'managedGrade')) return false;
  const grade = clip.managedGrade;
  // Keep unsupported data out of any route that could display an ungraded image.
  if (managedGradeSettingsError(grade)) return true;
  return grade.enabled && (managedCurveActive(grade.luminanceCurveNits) ||
    (grade.version===3 && selectiveIsActive(grade.selective)) ||
    (grade.version >= 2 && (Object.values(grade.rgbCurves).some(managedCurveActive) ||
      !!grade.lut?.enabled && grade.lut.strength > 0)));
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
  retainedManagedDraft = null;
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
    return `${mode} requires clearing this clip’s legacy SDR grade before editing its managed grade.`;
  }
  if(clip.kind==='image')return /\.(png|jpe?g)$/i.test(asset.path||asset.name||'')?'':'Managed still grading supports PNG and JPEG.';
  if (clip.kind !== 'video') return 'Choose a supported video or still-image clip.';
  const override = clip.inputColor;
  const profile = override?.profile;
  const rec709 = asset.colorPrimaries === 'bt709' && asset.colorTransfer === 'bt709' && asset.colorSpace === 'bt709';
  const pq = asset.colorPrimaries === 'bt2020' && asset.colorTransfer === 'smpte2084' && asset.colorSpace === 'bt2020nc';
  const supported = !profile || profile === 'source' ? rec709 || pq : ['rec709', 'pq2020', 'hlg-bt2100-1000-v1', 'samsung-log-2025-v1'].includes(profile);
  if (!supported) {
    return 'Choose the correct Rec.709, PQ, HLG or Samsung Log interpretation in Technical input color.';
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
  if (managed) {
    const reason = managedGradeSettingsError(grade.managedGrade) || managedLutDependencyError(grade.managedGrade, state.luts);
    if (reason) throw Error(reason);
  }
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
    toast(grade.managedGrade ? 'Copied managed color grade.' : 'Copied creative preset, curves, wheels and project LUT with its strength.');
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
function createGradePreviewQueue(render, cancel=()=>{}) {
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
      cancel();
      queued = {...job, serial: ++serial};
      if (!running) void drain();
    },
    clear() { ++serial; queued = null; cancel(); },
  };
}

let gradeOperation=null, gradeView=null, gradeOrder=0;
const gradePreviewQueue = createGradePreviewQueue(async ({context, payload}, current) => {
  await gradeAtRevision(context);
  if (!current()) return;
  gradeView??=crypto.randomUUID();
  const operation={owner:[gradeView,++gradeOrder],controller:new AbortController(),id:null};
  gradeOperation=operation;
  try{
    const image=await pictureRequest(payload.frame,Number($('programResolution').value)||960,false,operation,current,payload);
    return image?.src;
  }finally{if(gradeOperation===operation)gradeOperation=null;}
},()=>{if(gradeOperation)cancelRenderedOperation(gradeOperation);});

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

function gradeSelectionMatches(context, clipId) {
  return state === context.project && gradeOwnerMatches(context) && modified === context.revision &&
    editingIds().length === 1 && chosenClip(clipId);
}

function managedDraftMatches(entry) {
  const {context, target, saved, output, grade} = entry;
  if (!gradeSelectionMatches(context, target.clip.id) || JSON.stringify(state.output.color) !== output) return false;
  try {
    const current = gradeTargets([target.clip.id])[0];
    return current.clip === target.clip && current.track === target.track && current.asset === target.asset &&
      JSON.stringify(current.clip.managedGrade) === saved && !managedGradeReason(current) &&
      !managedLutDependencyError(grade, state.luts);
  } catch {
    return false;
  }
}

function gradeDialogContextChanged() {
  if (retainedManagedDraft && !managedDraftMatches(retainedManagedDraft)) retainedManagedDraft = null;
  if (activeGradeDialog?.open) activeGradeDialog.checkContext();
}

function gradeDialog() {
  if (activeGradeDialog?.open) return;
  activeGradeDialog?.remove();
  gradeDialogContextChanged();
  const reason = gradeOpenReason();
  if (reason) return toast(reason, true);
  const ids = editingIds();
  const target = gradeTargets(ids)[0];
  const opening = gradeContext();
  const saved = gradeValues(target.clip);
  const managed = !!state.output.color || managedGradeActive(target.clip);
  const blocked = managed ? managedGradeReason(target) : '';
  const invalidSaved = Object.hasOwn(target.clip, 'managedGrade') && managedGradeSettingsError(target.clip.managedGrade);
  const retained = retainedManagedDraft;
  retainedManagedDraft = null;
  const origin = document.activeElement;
  const dlg = document.createElement('dialog');
  dlg.className = 'motion-dialog grading-dialog';
  dlg.id = 'colorGradeDialog';
  dlg.setAttribute('aria-labelledby', 'gradeTitle');
  const current = () => dlg.open && gradeSelectionMatches(opening, ids[0]);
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
  if (managed && (invalidSaved || blocked && (state.output.color && gradeIsActive(saved) ||
      !Object.hasOwn(target.clip, 'managedGrade')))) {
    dlg.classList.add('grade-compatibility');
    dlg.innerHTML = `<h2 id="gradeTitle">Managed color grade</h2><p id="gradeCompatibility"></p>
      <p id="gradeExisting" class="grade-note" hidden>Clear the existing creative grade to use the managed compositor. Technical color and other effects are kept.</p>
      <p id="gradeCommitStatus" role="status"></p>
      <div class="property-actions"><button type="button" class="button secondary" id="gradeCancel" autofocus>Close</button>
      <button type="button" class="button secondary" id="gradeClear" hidden>Clear creative grade</button></div>`;
    document.body.append(dlg);
    $('gradeCompatibility').textContent = invalidSaved || blocked;
    $('gradeCancel').onclick = () => dlg.close();
    const clear = $('gradeClear');
    clear.hidden = $('gradeExisting').hidden = !!invalidSaved || !state.output.color || !gradeIsActive(saved);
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
    const keepDraft = blocked ? null : (grade, channel) => {
      retainedManagedDraft = {grade, channel, context: opening, target,
        saved: JSON.stringify(target.clip.managedGrade), output: JSON.stringify(state.output.color)};
    };
    setupManagedGradeEditor(dlg, target, blocked, current, ids, retained, keepDraft);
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

function gradeFooterMarkup(reset, keepDraft = false) {
  return `<div class="grade-footer"><p id="gradeCommitStatus" role="status"></p><div class="property-actions">
    <button type="button" class="button secondary" id="gradeReset">${reset}</button>
    ${keepDraft ? '<button type="button" class="button secondary" id="gradeReturn" title="Keep this draft for the selected clip">Return to workspace</button>' : ''}
    <button type="button" class="button secondary" id="gradeCancel">Cancel</button>
    <button type="button" class="button primary" id="gradeApply">Apply grade</button>
  </div></div>`;
}

function gradeLutFields(managed = false) {
  const description = managed ? ' aria-describedby="managedLutContract"' : '';
  return `<div class="property grade-field"><label for="gradeLut">Project LUT</label><select id="gradeLut"${description}></select></div>
    <div class="property grade-field"><label for="gradeLutStrength">LUT strength (%)</label>
      <div class="grade-strength"><input type="range" id="gradeLutStrength" min="0" max="100" step="1">
        <input aria-label="LUT strength (%)" type="number" id="gradeStrengthValue" min="0" max="100" step="${managed ? 'any' : '1'}" required></div></div>
    <p id="gradeLutInfo"></p>`;
}

function gradeImportMarkup(help) {
  return `<details id="gradeLibrary"><summary>Import a 3D .cube to the project library</summary>
    <p class="grade-note">${help}</p>
    <div class="property grade-import"><input type="file" id="importLut" accept=".cube" aria-label="Choose a 3D cube file">
      <button type="button" class="button secondary" id="gradeImport" disabled>Import LUT</button></div>
    <p id="gradeImportStatus" role="status"></p>
  </details>`;
}

function populateProjectLuts(select, id) {
  const library = state.luts || {};
  select.replaceChildren(new Option('None', ''), ...Object.entries(library).map(([key, entry]) => new Option(entry.name, key)));
  if (id && !Object.hasOwn(library, id)) select.add(new Option('Missing LUT', id));
  select.value = id || '';
}

function setupGradeImport(current, interpretation) {
  const fileInput = $('importLut'), importButton = $('gradeImport'), status = $('gradeImportStatus');
  fileInput.onchange = () => { importButton.disabled = !fileInput.files.length; status.textContent = ''; };
  importButton.onclick = async () => {
    const file = fileInput.files[0];
    if (!file || fileInput.disabled || !current()) return;
    const owner = gradeOwner(), project = state;
    fileInput.disabled = importButton.disabled = true;
    status.textContent = 'Importing LUT…';
    try {
      if (file.size > 40*1024**2) throw Error('Choose a .cube file under 40 MiB containing a 2–65-point 3D grid.');
      const text = await file.text();
      if (!current()) return;
      const result = await request('lut/import', 'POST', {...owner, name: file.name, text, ...(interpretation ? {interpretation} : {})});
      if (project !== state || !gradeOwnerMatches(owner)) return;
      // Import owns a project-library entry. Only explicit selection changes the clip draft.
      state.luts ??= {};
      state.luts[result.id] = {name: result.name, size: result.size};
      if (current()) {
        fileInput.value = '';
        status.textContent = `Imported ${result.name}. Choose it from Project LUT to apply it to this clip.`;
      }
      if (activeGradeDialog?.open) activeGradeDialog.refreshLuts?.();
    } catch (error) {
      if (current()) status.textContent = error.message;
    } finally {
      fileInput.disabled = false;
      importButton.disabled = !fileInput.files.length;
    }
  };
}

function drawManagedGrade(canvas, outputs, enabled, channel) {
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
  ctx.strokeStyle = ctx.fillStyle = enabled ? gradeChannels[channel] || '#d4bc98' : '#b7b7b7';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(x(0), y(0));
  for (let i=1; i<inputs.length; i++) ctx.lineTo(x(inputs[i]), y(knots[i]));
  ctx.stroke();
  for (const [i, input] of inputs.entries()) {
    ctx.beginPath(); ctx.arc(x(input), y(knots[i]), 3, 0, 2*Math.PI); ctx.fill();
  }
}

function setupManagedGradeEditor(dlg, target, blocked, current, ids, retained, keepDraft) {
  dlg.innerHTML = `<h2 id="gradeTitle">Managed color grade</h2>
    <div class="grade-editor">
      <div>
        <div class="property"><label class="grade-check"><input type="checkbox" id="managedCurveEnabled" autofocus> Enable managed grade</label></div>
        <section class="grade-section managed-curve" aria-labelledby="managedCurvesHeading">
          <h3 id="managedCurvesHeading">Curves</h3>
          <div class="property grade-field"><label for="managedCurveChannel">Curve</label><select id="managedCurveChannel">
            ${Object.entries(managedCurveLabels).map(([key, label]) => `<option value="${key}">${label}</option>`).join('')}
          </select></div>
          <canvas id="managedCurveGraph" width="420" height="200" role="img"></canvas>
          <div class="property managed-curve-numbers" role="group" aria-label="Curve output values">
            ${managedGradeInputs.map(input => `<label for="managedCurve${input}">Output at ${input} cd/m²
              <input id="managedCurve${input}" aria-describedby="managedCurveHelp gradeCommitStatus"
                type="number" step="any" min="${input/4}" max="${Math.min(input*4, managedGradePeak)}" required></label>`).join('')}
          </div>
          <p id="managedCurveHelp" class="grade-note"></p>
          <div class="property-actions"><button type="button" class="button secondary" id="managedResetChannel">Reset selected curve</button></div>
        </section>
        <section class="grade-section" aria-labelledby="gradeLutHeading">
          <h3 id="gradeLutHeading">Creative 3D LUT</h3>
          <p class="grade-note" id="managedLutContract">Use a .cube designed for linear Rec.2020/D65 input and output, with 1.0 at 1,000 cd/m². The LUT follows the curves.</p>
          ${gradeLutFields(true)}
          <div class="property-actions grade-lut-actions">
            <label class="grade-check"><input type="checkbox" id="managedLutEnabled"> Enable LUT</label>
            <button type="button" class="button secondary" id="managedRemoveLut">Remove LUT</button>
          </div>
          ${gradeImportMarkup('Choose a 2–65-point 3D grid with a 0–1 input domain and output samples from −1 to 2. Import embeds the original table in this project. Select it above to use it on the clip.')}
        </section>
        <div id="selectiveGradeControls"></div>
      </div>
      ${gradeAuditionMarkup(true)}
    </div>${gradeFooterMarkup('Reset managed grade', !!keepDraft)}`;
  document.body.append(dlg);
  const saved = managedGradeValues(target.clip);
  const enable = $('managedCurveEnabled'), canvas = $('managedCurveGraph');
  const curve = $('managedCurveChannel'), help = $('managedCurveHelp');
  const fields = managedGradeInputs.map(input => $(`managedCurve${input}`));
  const lut = $('gradeLut'), lutEnable = $('managedLutEnabled'), remove = $('managedRemoveLut');
  const slider = $('gradeLutStrength'), strength = $('gradeStrengthValue'), lutInfo = $('gradeLutInfo');
  const status = $('gradeCommitStatus');
  const defaultGrade = managedGradeValues().managedGrade;
  const strengthPercent = value => Number((value*100).toPrecision(12));
  let curves, assignment, strengthValid;
  curve.value = retained?.channel ?? 'luminance';
  const selectedOutputs = () => curves[curve.value] ?? managedGradeInputs;
  const selectiveUI=setupSelectiveGrade($('selectiveGradeControls'),target,{
    current,read:()=>readDraft().managedGrade,load:grade=>{setValues(grade);changed();},
    change:()=>{changed();},saved:saved.managedGrade,
  });
  function readDraft() {
    const {luminance, ...rgbCurves} = curves;
    const managedGrade = {version: 1, enabled: enable.checked, luminanceCurveNits: luminance};
    if (saved.managedGrade.version >= 2 || selectiveUI.value || assignment || Object.keys(rgbCurves).length) {
      Object.assign(managedGrade, {version: 2, rgbCurves, lut: assignment});
    }
    if(selectiveUI.value)Object.assign(managedGrade,{version:3,selective:selectiveUI.value});
    return {managedGrade: structuredClone(managedGrade)};
  }
  function validation() {
    for (const [channel, outputs] of Object.entries(curves)) {
      const error = managedGradeValidation(outputs);
      if (error) return `${managedCurveLabels[channel]} · ${error}`;
    }
    if (!strengthValid) return 'Enter a LUT strength from 0 to 100%.';
    const draft = readDraft();
    return managedLutDependencyError(draft.managedGrade, state.luts) ||
      (blocked && managedGradeActive(draft) ? 'Bypass or reset the grade to apply this edit.' : '');
  }
  const paint = () => {
    const outputs = selectedOutputs();
    for (const [i, field] of fields.entries()) {
      const value = outputs[i];
      field.setAttribute('aria-invalid', String(!Number.isFinite(value) || value < Number(field.min) ||
        value > Number(field.max) || (i > 0 && value < outputs[i-1])));
    }
    status.textContent = validation();
    drawManagedGrade(canvas, outputs, enable.checked, curve.value);
  };
  function showCurve() {
    const channel = curve.value, label = managedCurveLabels[channel];
    const outputs = selectedOutputs();
    for (const [i, field] of fields.entries()) {
      const value = outputs[i];
      field.value = Number.isFinite(value) ? value : '';
      field.setAttribute('aria-label', `${label} output at ${managedGradeInputs[i]} cd/m² input`);
    }
    canvas.setAttribute('aria-label', `${label} curve with input and output in candelas per square metre.`);
    const operation = channel === 'luminance' ? 'Scales all three RGB components by the same luminance gain.' :
      channel === 'master' ? 'Maps each RGB component separately before the Red, Green and Blue curves.' :
      `Maps the ${label.toLowerCase()} component after Master RGB.`;
    help.textContent = `${operation} Keep each output at least as high as the preceding value.`;
  }
  function paintLut(infoOnly = false) {
    const entry = state.luts?.[assignment?.id];
    const percent = strengthPercent(assignment?.strength ?? 1);
    strength.disabled = slider.disabled = lutEnable.disabled = !entry;
    remove.disabled = !assignment;
    lutEnable.checked = assignment?.enabled ?? false;
    slider.value = percent;
    if (!infoOnly) {
      strength.value = percent;
      strengthValid = true;
    }
    strength.setAttribute('aria-invalid', String(!strengthValid));
    lutInfo.textContent = entry ? `${entry.size}³ grid · ${!assignment.enabled ? 'Bypassed' : `${percent}% strength`}` :
      assignment ? 'This LUT is missing. Import it again or remove the assignment.' : '';
  }
  function refreshLuts() {
    populateProjectLuts(lut, assignment?.id);
    paintLut(true);
    paint();
  }
  function setValues(grade) {
    selectiveUI.set(grade.selective);
    enable.checked = grade.enabled;
    curves = {luminance: grade.luminanceCurveNits.slice(), ...structuredClone(grade.rgbCurves ?? {})};
    assignment = grade.lut ? {...grade.lut} : null;
    showCurve();
    paintLut();
    refreshLuts();
  }
  setValues(retained?.grade ?? saved.managedGrade);
  const {clearDraftImage, paintButtons} = setupGradeAudition(dlg, target, current, ids, {
    saved, readDraft, blocked, invalid: () => !!validation(), reset: () => setValues(defaultGrade),
    keepDraft: keepDraft && (() => keepDraft(readDraft().managedGrade, curve.value)),
  });
  dlg.refreshLuts = () => { refreshLuts(); paintButtons(); };
  const changed = () => { paint(); clearDraftImage(); };
  function editNumber(field, edit) {
    field.oninput = edit;
    field.onkeydown = event => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      event.preventDefault();
      if (!Number.isFinite(field.valueAsNumber)) return;
      field.value = clamp(field.valueAsNumber+(event.key === 'ArrowUp' ? 1 : -1), Number(field.min), Number(field.max));
      edit();
    };
  }
  enable.onchange = changed;
  curve.onchange = () => { showCurve(); paint(); };
  for (const field of fields) editNumber(field, () => {
    const outputs = fields.map(input => input.valueAsNumber);
    if (curve.value === 'luminance' || managedCurveActive(outputs)) curves[curve.value] = outputs;
    else delete curves[curve.value];
    changed();
  });
  $('managedResetChannel').onclick = () => {
    if (curve.value === 'luminance') curves.luminance = managedGradeInputs.slice();
    else delete curves[curve.value];
    showCurve();
    changed();
  };
  lut.onchange = () => {
    assignment = lut.value ? {id: lut.value, interpretation: managedLutInterpretation, enabled: true, strength: 1} : null;
    paintLut();
    changed();
  };
  remove.onclick = () => { lut.value = ''; lut.onchange(); };
  lutEnable.onchange = () => {
    assignment.enabled = lutEnable.checked;
    paintLut(true);
    changed();
  };
  slider.oninput = () => {
    assignment.strength = slider.valueAsNumber/100;
    paintLut();
    changed();
  };
  editNumber(strength, () => {
    const value = strength.valueAsNumber;
    strengthValid = Number.isFinite(value) && value >= 0 && value <= 100;
    if (strengthValid) assignment.strength = value/100;
    paintLut(true);
    changed();
  });
  setupGradeImport(current, managedLutInterpretation);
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
          ${gradeLutFields()}
          ${gradeImportMarkup('Choose a 2–65 grid with a 0–1 input domain. Out-of-range output samples are embedded unchanged and clipped during SDR evaluation. Import embeds the LUT in this project. Select it above to use it on the clip.')}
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
  dlg.refreshLuts = () => { populateProjectLuts(lut, settings.draft.lutId); lutDetails(); };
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
  setupGradeImport(current);

  function paintSettings() {
    preset.value = settings.draft.grade;
    populateProjectLuts(lut, settings.draft.lutId);
    strength.value = lutDetails();
    numberState(strength, true);
    drawCurve();
    drawWheels.forEach(draw => draw());
  }
  paintSettings();
}

function setupGradeAudition(dlg, target, current, ids, {saved, readDraft, reset, invalid, blocked = '', keepDraft = null}) {
  const image = $('gradePreviewImage'), previewButton = $('gradePreview'), compare = $('gradeCompare'), seekButton = $('gradeSeek');
  const status = $('gradePreviewStatus'), commitStatus = $('gradeCommitStatus'), apply = $('gradeApply');
  const back = keepDraft && $('gradeReturn');
  const images = {};
  const locate = frame => blocked ? {reason: blocked} : gradePreviewLocation(target, frame);
  let frame = frameIndex(playhead), location = locate(frame), compareSaved = false, applying = false;

  const paintButtons = () => {
    apply.disabled = applying || invalid();
    if (back) back.disabled = apply.disabled;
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
      clipId: target.clip.id, frame, grade: showSaved ? saved : readDraft(),selection:!showSaved&&!!$('managedSelectionView')?.checked};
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
    dlg.refreshSelectiveClock?.();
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
  if (back) back.onclick = () => {
    if (back.disabled || !current()) return;
    keepDraft();
    dlg.close();
    toast('Draft kept for this clip. Open Color grade to resume.');
  };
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
