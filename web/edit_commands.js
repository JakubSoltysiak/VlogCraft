let multiple=new Set();
function editingIds(){
  if(!selectedId)return [];
  return multiple.has(selectedId)?[...multiple]:[selectedId];
}
function chosenClip(id){return id===selectedId || (multiple.has(selectedId)&&multiple.has(id));}
function commitEdit(command,args={},ids=editingIds(),prepare){
  try{
    const change=['nest','expand'].includes(command)?nestEdit(state.tracks,ids,command,sequenceRate(),uid):editTimeline(state.tracks,state.assets,sequenceRate(),ids,command,args,uid);
    masteringEditGuard(change.tracks,state.output,state.assets);
    prepare?.(change);
    snapshot();state.tracks=change.tracks;multiple=new Set(change.ids);selectedId=change.ids[0]||null;
    redraw();save();return true;
  }catch(error){toast(error.message,true);redraw();return false;}
}
function commandDialog(){
  const current=sel();if(!current)return toast('Select a timeline clip',true);
  const dialog=document.createElement('dialog');dialog.className='motion-dialog';
  dialog.setAttribute('aria-labelledby','timelineEditHeading');
  dialog.innerHTML=`<form>
    <h2 id="timelineEditHeading">Timeline edit</h2>
    <div class="property"><label for="timelineEditCommand">Operation</label>
      <select id="timelineEditCommand" name="command">
        <option value="roll">Roll outgoing cut</option><option value="slip">Slip source range</option>
        <option value="slide">Slide between adjacent clips</option><option value="move">Move selection</option>
        <option value="extractAudio">Separate and link camera audio</option><option value="nest">Nest selected clips</option>
        <option value="expand">Expand nested sequence</option><option value="link">Link selected clips</option>
        <option value="unlink">Unlink selection</option>
      </select>
    </div>
    <div class="property offset"><label for="timelineEditOffset">Offset (sequence frames)</label>
      <input id="timelineEditOffset" name="offset" type="number" step="1" value="1" aria-describedby="timelineEditNote">
    </div>
    <p id="timelineEditNote" class="dialog-note">Ctrl-click clips to select across tracks. Negative offsets move earlier.</p>
    <div class="property-actions"><button type="button" class="button secondary">Cancel</button><button class="button primary">Apply</button></div>
  </form>`;
  document.body.appendChild(dialog);
  const form=dialog.querySelector('form'),f=form.elements;
  f.command.onchange=()=>dialog.querySelector('.offset').hidden=['link','unlink','extractAudio','nest','expand'].includes(f.command.value);
  dialog.querySelector('[type=button]').onclick=()=>dialog.close();
  form.onsubmit=e=>{e.preventDefault();if(commitEdit(f.command.value,{frames:f.offset.valueAsNumber}))dialog.close();};
  dialog.onclose=()=>dialog.remove();dialog.showModal();
}
