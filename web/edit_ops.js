function masteringRecipe(owner,effect){
  const recipe=owner?.mastering?.[effect];
  if(!recipe||recipe.enabled===false)return null;
  if(effect==='normalization'&&recipe.gainDb===0)return null;
  if(effect==='compressor'&&recipe.ratio===1&&recipe.makeupDb===0)return null;
  return recipe;
}

function masteringActive(project){
  function tracksActive(tracks){
    return tracks.some(track=>masteringRecipe(track,'normalization')||masteringRecipe(track,'duck')||
      track.clips.some(clip=>masteringRecipe(clip,'normalization')||masteringRecipe(clip,'compressor')||
        (clip.kind==='sequence'&&tracksActive(clip.children))));
  }
  return !!(masteringRecipe(project?.output,'limiter')||(project&&tracksActive(project.tracks)));
}

function masteringEditGuard(tracks,output,assetList){
  if(tracks.some(t=>masteringRecipe(t,'normalization')&&t.clips.some(c=>masteringRecipe(c,'normalization'))))
    throw Error('Bypass normalization on the incoming clip or destination track before moving it there.');
  if(!masteringActive({tracks,output}))return;
  if(tracks.some(t=>t.clips.some(c=>c.kind==='sequence')))
    throw Error('Bypass mastering before nesting tracks.');
  const assets=new Map(assetList.map(asset=>[asset.id,asset]));
  if(tracks.some(t=>t.clips.some(c=>{
    if(c.audioDetached)return false;
    const asset=assets.get(c.assetId);
    return asset?.hasAudio&&((asset.audioChannels!=null&&![1,2].includes(asset.audioChannels))||
      (asset.audioChannelLayout&&!['mono','stereo','unknown'].includes(asset.audioChannelLayout)));
  })))throw Error('Mastering requires mono or stereo source audio. Bypass mastering before placing this source.');
}

function timelineEditEntries(tracks) {
  return tracks.flatMap(track=>track.clips.map(clip=>({track,clip})));
}

function linkedTimelineSelection(entries,ids) {
  const chosen=new Set(ids);
  const links=new Set(entries.filter(e=>chosen.has(e.clip.id)&&e.clip.linkId).map(e=>e.clip.linkId));
  return entries.filter(e=>chosen.has(e.clip.id)||links.has(e.clip.linkId));
}

function requireTimelineUnlocked(track,clip) {
  if(track.locked||clip?.locked)throw Error('The edit touches a locked clip or track');
}

function acceptsCaptionClip(track,clip) {
  return (track.role==='captions')===(clip.textLayout==='caption');
}

function captionFrameRange(clip,fps) {
  return [Math.round(clip.position*fps),Math.round((clip.position+(clip.end-clip.start)/clip.speed)*fps)];
}

const captionLaneLimit=10000;
function requireCaptionLane(track,fps) {
  if(track.role!=='captions')return;
  if(track.clips.length>captionLaneLimit)throw Error('The caption lane can hold up to 10,000 cues.');
  let previous=null;
  const ranges=track.clips.map(clip=>captionFrameRange(clip,fps)).sort((a,b)=>a[0]-b[0]);
  for(const [first,last] of ranges){
    if(!Number.isSafeInteger(first)||!Number.isSafeInteger(last)||first<0||last<=first)
      throw Error('Each caption needs at least one sequence frame.');
    if(previous!==null&&first<previous)
      throw Error('Captions overlap at frame '+first+'. Choose a free range on the caption lane.');
    previous=last;
  }
}

function requireTimelineSource(clip,track,assets,removed) {
  if(!acceptsCaptionClip(track,clip))
    throw Error('Caption cues belong on the caption lane. Place other clips on a regular track.');
  if(clip.kind==='title'&&track.type==='video')return;
  const asset=assets.get(clip.assetId);
  if(!asset||asset.missing||removed?.has(clip.assetId))throw Error('Restore or relink the source media before editing here');
  if(track.type==='audio'?(clip.kind!=='audio'||!asset.hasAudio):clip.kind!==asset.kind||!['video','image'].includes(clip.kind))
    throw Error('That media does not have a compatible stream for this track');
}

function requireTimelineTiming(clip,asset,start,end) {
  if(![clip.position,clip.start,clip.end,clip.speed].every(Number.isFinite)||clip.speed<=0||
    start<0||end<=start||clip.start< -1e-9)throw Error('At least one frame of media must remain');
  if(asset&&asset.kind!=='image'&&clip.end>asset.duration+1e-7)throw Error('The edit exceeds the source handle');
}

function captureTimelineClips(tracks,assetList,fps,ids,{cut=false,removed}={}) {
  if(!ids.length)throw Error('Select one or more timeline clips');
  const entries=timelineEditEntries(tracks);
  const selection=linkedTimelineSelection(entries,ids);
  if(!selection.length)throw Error('Select one or more timeline clips');
  const included=new Map(selection.map(e=>[e.clip.id,e]));
  if(ids.some(id=>!included.has(id)))throw Error('The selection changed. Select the timeline clips again.');
  const assets=new Map(assetList.map(asset=>[asset.id,asset]));
  const linkedAudio=new Map();
  const first=clip=>Math.round(clip.position*fps);
  let anchor=Infinity;
  for(const {track,clip} of selection){
    if(cut)requireTimelineUnlocked(track,clip);
    if(clip.kind==='sequence')throw Error('Expand nested sequences before copying or cutting their clips');
    requireTimelineSource(clip,track,assets,removed);
    const end=Math.round((clip.position+(clip.end-clip.start)/clip.speed)*fps);
    requireTimelineTiming(clip,assets.get(clip.assetId),first(clip),end);
    anchor=Math.min(anchor,first(clip));
    if(clip.kind==='audio'&&clip.linkId){
      if(!linkedAudio.has(clip.linkId))linkedAudio.set(clip.linkId,new Set());
      linkedAudio.get(clip.linkId).add(clip.assetId);
    }
  }
  for(const {track,clip} of entries){
    if(clip.transitionIn){
      const outgoing=included.get(clip.transitionIn.from);
      if((included.has(clip.id)||outgoing)&&(!included.has(clip.id)||outgoing?.track!==track))
        throw Error('Select both clips at each affected transition, or remove the transition first.');
    }
    if(clip.captionFor&&included.has(clip.id)!==included.has(clip.captionFor))
      throw Error('Select the caption and its associated clip together.');
  }
  for(const {clip} of selection){
    if(clip.audioDetached&&!linkedAudio.get(clip.linkId)?.has(clip.assetId))
      throw Error('Link the separated camera audio to its video before copying or cutting it.');
  }
  return {
    fps,
    items:selection.map(({track,clip})=>({trackId:track.id,trackType:track.type,
      offset:first(clip)-anchor,clip:structuredClone(clip)})),
  };
}

function clipboardDestinations(tracks,clipboard,targetId) {
  const destinations=new Map();
  const singleTrack=clipboard.items.every(item=>item.trackId===clipboard.items[0].trackId);
  for(const {trackId,trackType,clip} of clipboard.items){
    if(destinations.has(trackId))continue;
    const id=singleTrack&&targetId?targetId:trackId;
    const track=tracks.find(t=>t.id===id);
    if(!track)throw Error(singleTrack?'Select a compatible destination track.':'Restore the original destination tracks for this multi-track selection.');
    if(track.type!==trackType)throw Error('Choose a destination track of the same type as the copied clips.');
    if(!acceptsCaptionClip(track,clip))
      throw Error('Choose the caption lane for caption cues or a regular track for other clips.');
    requireTimelineUnlocked(track);
    destinations.set(trackId,track);
  }
  return destinations;
}

/* All operations edit a private copy. A rejected edit leaves the caller's timeline intact. */
function editTimeline(tracks, assetList, fps, ids, command, args={}, makeId=()=>crypto.randomUUID().replaceAll('-','')) {
  const result=structuredClone(tracks);
  const assets=new Map(assetList.map(a=>[a.id,a]));
  const entries=timelineEditEntries(result);
  const frame=t=>Math.round(t*fps), seconds=n=>n/fps;
  const first=c=>frame(c.position), last=c=>frame(c.position+(c.end-c.start)/c.speed);
  const n=args.frames??0;
  if(!Number.isSafeInteger(n))throw Error('Enter a whole number of sequence frames');
  function unlocked(t,c){
    if(c?.kind==='sequence' && !['move','delete','duplicate'].includes(command))throw Error('Expand the sequence to edit its source ranges');
    requireTimelineUnlocked(t,c);
  }
  function validate(c){
    requireTimelineTiming(c,assets.get(c.assetId),first(c),last(c));
  }
  function left(c,at,exact=false){
    const d=(exact?seconds(at)-c.position:seconds(at-first(c)))*c.speed;
    if(c.kind==='title'||c.kind==='image'){
      c.end-=d;
      if(c.keys && d!==0)for(const [prop,keys] of Object.entries(c.keys)){
        if(!keys.length)continue;
        const current=interpolate(keys,c[prop],d);
        const boundary=exact?keys.findLast(k=>k.time<=d):null;
        if(boundary?.time===d)c.keys[prop]=[{...boundary,time:0},...keys.filter(k=>k.time>d).map(k=>({...k,time:k.time-d}))];
        else c.keys[prop]=[{time:0,value:current,mode:boundary?.mode||'linear'},...keys.filter(k=>k.time>d).map(k=>({...k,time:k.time-d}))];
      }
    }else c.start+=d;
    c.position=seconds(at);validate(c);
  }
  function right(c,at,exact=false){
    c.end=c.start+(exact?seconds(at)-c.position:seconds(at-first(c)))*c.speed;validate(c);
  }
  function split(t,c,at,linkMap,exact=false,nextId=makeId){
    if(at<=first(c)||at>=last(c))throw Error('Place the playhead inside each selected clip');
    const tail=structuredClone(c);tail.id=nextId();
    delete tail.transitionIn;
    for(const adjacent of t.clips)if(adjacent.transitionIn?.from===c.id)adjacent.transitionIn.from=tail.id;
    left(tail,at,exact);right(c,at,exact);c.fadeOut=0;tail.fadeIn=0;
    if(exact)delete tail.wipe;
    if(c.linkId){
      if(!linkMap.has(c.linkId))linkMap.set(c.linkId,nextId());
      tail.linkId=linkMap.get(c.linkId);
    }
    t.clips.push(tail);return tail;
  }
  function neighbor(t,c,before){
    const matches=t.clips.filter(other=>other!==c && (before?last(other)===first(c):first(other)===last(c)));
    if(matches.length!==1)throw Error('This edit needs a single adjacent clip at the cut');
    const other=matches[0];unlocked(t,other);
    if(other.linkId)throw Error('Unlink the adjacent clip before changing its handle independently');
    return other;
  }
  function rippleInsert(additions,at,end,nextId=makeId){
    const destinations=new Set(additions.map(({track})=>track));
    const insertions=new Map(),groups=new Map(),linkMap=new Map();
    for(const entry of entries){
      const {track,clip}=entry;
      if(clip.linkId){
        if(!groups.has(clip.linkId))groups.set(clip.linkId,[]);
        groups.get(clip.linkId).push(entry);
      }
      if(destinations.has(track)&&last(clip)>at)insertions.set(entry,first(clip)<at?'split':'move');
    }
    for(const [entry,action] of insertions){
      const {clip}=entry;
      if(!clip.linkId){
        if(clip.audioDetached)throw Error('Link the separated camera audio before inserting here');
        continue;
      }
      const group=groups.get(clip.linkId);
      if(group.length<2||group.some(({clip:c})=>last(c)<=at || (first(c)<at)!==(action==='split')))
        throw Error('This cut would separate linked clips. Choose a cut through all linked clips.');
      if(clip.audioDetached && !group.some(({track:t,clip:c})=>t.type==='audio'&&c.assetId===clip.assetId&&
        c.start===clip.start&&c.end===clip.end&&c.speed===clip.speed&&Math.abs(c.position-clip.position)<1e-9))
        throw Error('Align the linked camera audio with its video before inserting here');
      for(const partner of group)insertions.set(partner,action);
    }
    if(command==='paste'){
      const actions=new Map([...insertions].map(([{clip},action])=>[clip.id,action]));
      for(const {clip} of entries){
        if(!clip.captionFor)continue;
        const caption=actions.get(clip.id),subject=actions.get(clip.captionFor);
        if(caption!==subject||caption==='split')
          throw Error('This insertion would separate a caption from its clip. Choose another cut or turn on Auto-Append Media.');
      }
    }
    const changed=new Map();
    for(const {track,clip} of additions){
      if(!changed.has(track))changed.set(track,new Set());
      changed.get(track).add(clip.id);
    }
    for(const [entry,action] of insertions){
      const {track:t,clip:c}=entry;
      unlocked(t,c);available(c,t);
      if(!changed.has(t))changed.set(t,new Set());
      const affected=changed.get(t);
      affected.add(c.id);
      if(action==='split'){
        validate(c);
        const elapsed=seconds(at)-c.position;
        if(elapsed<(c.fadeIn||0)||elapsed> (c.end-c.start)/c.speed-(c.fadeOut||0)||
          c.wipe&&elapsed<(c.wipeDuration||.5))
          throw Error('Choose an insertion point outside the clip fade or wipe');
        if((c.kind==='image'||c.kind==='title')&&Object.values(c.keys||{}).some(keys=>
          keys.some((key,i)=>keys[i+1]?.time>elapsed*c.speed&&key.time<elapsed*c.speed&&
            !['hold','linear'].includes(key.mode))))
          throw Error('Choose an insertion point outside the eased still-image or title animation');
        const tail=split(t,c,at,linkMap,true,nextId);
        tail.position=seconds(end);
        affected.add(tail.id);
      }else if(t.role==='captions')c.position=seconds(first(c)+end-at);
      else c.position+=seconds(end-at);
    }
    for(const {track,clip} of additions)track.clips.push(clip);
    for(const [track,affected] of changed)checkRippleTrack(track,affected);
    return {tracks:result,ids:additions.map(({clip})=>clip.id),changed:new Map([...changed].map(([t,set])=>[t.id,set]))};
  }
  if(['append','place','insert','overwrite'].includes(command)){
    const track=result.find(t=>t.id===args.trackId);if(!track)throw Error('Choose a destination track');
    unlocked(track);
    const fresh=structuredClone(args.clip);
    const at=command==='append'?track.clips.reduce((max,clip)=>Math.max(max,last(clip)),0):args.at;
    if(!Number.isSafeInteger(at)||at<0)throw Error('Invalid insertion frame');
    available(fresh,track);
    fresh.position=seconds(at);validate(fresh);
    const end=last(fresh);
    if(command==='insert')return rippleInsert([{track,clip:fresh}],at,end);
    for(const c of track.clips.slice()){
      const a=first(c),b=last(c);
      if(command!=='overwrite'||b<=at||a>=end)continue;
      unlocked(track,c);
      if(c.linkId)throw Error('The edit would separate linked media. Choose another range or unlink it.');
      if(a<at && b>end){
        const tail=structuredClone(c);tail.id=makeId();delete tail.transitionIn;
        for(const adjacent of track.clips)if(adjacent.transitionIn?.from===c.id)adjacent.transitionIn.from=tail.id;
        left(tail,end);right(c,at);track.clips.push(tail);
      }else if(a<at)right(c,at);
      else if(b>end)left(c,end);
      else track.clips.splice(track.clips.indexOf(c),1);
    }
    track.clips.push(fresh);
    requireCaptionLane(track,fps);
    return {tracks:result,ids:[fresh.id]};
  }
  function available(c,t){
    requireTimelineSource(c,t,assets,args.removed);
  }
  function checkRippleTrack(track, affected){
    requireCaptionLane(track,fps);
    const clips=[...track.clips].sort((a,b)=>first(a)-first(b));
    let endOfAny=0,endOfChanged=0;
    for(const c of clips){
      const changed=affected.has(c.id),start=first(c),end=last(c);
      if(start<(changed?endOfAny:endOfChanged)){
        const operation=command==='paste'&&!args.ripple?'Paste':'Ripple insert';
        throw Error(operation+' would overlap clips on '+(track.name||'the destination track')+'. Choose another playhead position.');
      }
      endOfAny=Math.max(endOfAny,end);
      if(changed)endOfChanged=Math.max(endOfChanged,end);
    }
    for(let i=0;i<clips.length;i++){
      const right=clips[i],transition=right.transitionIn;
      if(!transition)continue;
      const left=clips[i-1];
      if(!affected.has(right.id)&&!affected.has(transition.from))continue;
      const cut=first(right),before=Math.floor(transition.frames/2),after=transition.frames-before;
      const handles=(clip,outgoing)=>{
        if(['image','title'].includes(clip.kind))return true;
        const source=assets.get(clip.assetId);
        const limit=track.type==='video'?(source?.videoEnd||source?.duration):source?.duration;
        return (outgoing?limit-clip.end:clip.start)+1e-9>=seconds(outgoing?after:before)*clip.speed;
      };
      if(!left||left.id!==transition.from||last(left)!==cut||cut-before<first(left)||
        last(right)<cut+after||!handles(left,true)||!handles(right,false))
        throw Error('This placement would break a transition or its source handles. Choose another playhead position.');
    }
  }
  if(command==='paste'){
    const {at,clipboard,trackId,ripple}=args;
    if(!clipboard?.items.length)throw Error('Copy or cut timeline clips first');
    if(!Number.isSafeInteger(at)||at<0)throw Error('Choose a valid playhead frame');
    if(clipboard.fps!==fps&&clipboard.items.some(({clip})=>clip.transitionIn))
      throw Error('Copy the transition again at the current sequence frame rate.');
    const destinations=clipboardDestinations(result,clipboard,trackId);
    const reserved=new Set();
    for(const {clip} of [...entries,...clipboard.items]){
      reserved.add(clip.id);
      if(clip.linkId)reserved.add(clip.linkId);
    }
    const nextId=()=>{
      const id=makeId();
      if(!id||reserved.has(id))throw Error('Could not allocate a fresh clip identity. Try pasting again.');
      reserved.add(id);
      return id;
    };
    const clips=new Map(),groups=new Map();
    for(const {clip} of clipboard.items)clips.set(clip.id,nextId());
    let end=at;
    const additions=clipboard.items.map(item=>{
      const track=destinations.get(item.trackId);
      const clip=structuredClone(item.clip);
      clip.id=clips.get(clip.id);
      const positionFrame=at+Math.round(item.offset*fps/clipboard.fps);
      clip.position=seconds(positionFrame);
      if(clip.textLayout==='caption'){
        const [first,last]=captionFrameRange(item.clip,clipboard.fps);
        const endFrame=at+Math.round((item.offset+last-first)*fps/clipboard.fps);
        if(endFrame<=positionFrame)throw Error('A caption becomes shorter than one frame at the current sequence rate.');
        clip.end=seconds(endFrame-positionFrame);
      }
      if(!Number.isSafeInteger(positionFrame)||clip.position>1e12)throw Error('Choose an earlier playhead position.');
      if(clip.linkId){
        if(!groups.has(clip.linkId))groups.set(clip.linkId,nextId());
        clip.linkId=groups.get(clip.linkId);
      }
      if(clip.transitionIn)clip.transitionIn.from=clips.get(clip.transitionIn.from);
      if(clip.captionFor)clip.captionFor=clips.get(clip.captionFor);
      available(clip,track);validate(clip);
      end=Math.max(end,last(clip));
      return {track,clip};
    });
    if(ripple)return rippleInsert(additions,at,end,nextId);
    const affected=new Map();
    for(const {track,clip} of additions){
      track.clips.push(clip);
      if(!affected.has(track))affected.set(track,new Set());
      affected.get(track).add(clip.id);
    }
    for(const [track,ids] of affected)checkRippleTrack(track,ids);
    return {tracks:result,ids:additions.map(({clip})=>clip.id)};
  }
  const selection=linkedTimelineSelection(entries,ids);
  const selected=selection.map(e=>e.clip.id);
  if(!selection.length)throw Error('Select a timeline clip');
  for(const {track,clip} of selection)unlocked(track,clip);
  const captionTracks=new Set(selection.filter(({track})=>track.role==='captions').map(({track})=>track));
  if(captionTracks.size){
    const affected=new Set(selected);
    if(selection.some(({clip})=>clip.kind==='sequence')||
       entries.some(({clip})=>clip.captionFor&&(affected.has(clip.id)||affected.has(clip.captionFor))))
      throw Error('Edit captions separately from nested sequences and clips with legacy caption associations.');
    if(!['move','trimLeft','trimRight','split','roll','slide','delete','duplicate','rippleDelete'].includes(command))
      throw Error('This command is unavailable for caption cues.');
  }
  if(command==='rippleDelete'){
    if(selection.length!==1)throw Error('Ripple delete requires one independent clip on this track.');
    const [{track,clip}]=selection;
    const tail=last(clip),length=tail-first(clip);
    const downstream=track.clips.filter(c=>c!==clip&&first(c)>=tail);
    if(clip.linkId||downstream.some(c=>c.linkId))throw Error('Ripple delete requires independent clips on this track.');
    if(downstream.some(c=>c.locked))throw Error('Unlock downstream clips before a ripple delete.');
    track.clips=track.clips.filter(c=>c!==clip);
    for(const c of downstream)c.position=seconds(first(c)-length);
    requireCaptionLane(track,fps);
    return {tracks:result,ids:[]};
  }
  const idMap=new Map();
  const nextIds=[];
  const groupStart=Math.min(...selection.map(e=>first(e.clip)));
  const groupEnd=Math.max(...selection.map(e=>last(e.clip)));
  const groupLink=command==='link'?makeId():null;
  if(command==='link' && selection.length<2)throw Error('Select two or more clips to link');
  for(const {track,clip:c} of selection){
    switch(command){
      case 'move':
        c.position=seconds(first(c)+n);validate(c);break;
      case 'trimLeft':left(c,first(c)+n);break;
      case 'trimRight':right(c,last(c)+n);break;
      case 'split':nextIds.push(split(track,c,args.at,idMap).id);break;
      case 'slip':
        if(c.kind==='image'||c.kind==='title')throw Error('Slip requires timed source media');
        c.start+=seconds(n)*c.speed;c.end+=seconds(n)*c.speed;validate(c);break;
      case 'roll':{
        const after=neighbor(track,c,false),boundary=last(c)+n;
        right(c,boundary);left(after,boundary);break;
      }
      case 'slide':{
        const before=neighbor(track,c,true),after=neighbor(track,c,false);
        right(before,first(c)+n);left(after,last(c)+n);c.position=seconds(first(c)+n);validate(c);break;
      }
      case 'delete':track.clips.splice(track.clips.indexOf(c),1);break;
      case 'duplicate':{
        const copy=structuredClone(c);copy.id=makeId();copy.position=seconds(first(c)+groupEnd-groupStart);
        delete copy.transitionIn;
        if(copy.linkId){if(!idMap.has(copy.linkId))idMap.set(copy.linkId,makeId());copy.linkId=idMap.get(copy.linkId);}
        track.clips.push(copy);nextIds.push(copy.id);break;
      }
      case 'link':c.linkId=groupLink;break;
      case 'unlink':delete c.linkId;break;
      case 'extractAudio':{
        if(c.kind!=='video'||!assets.get(c.assetId)?.hasAudio||c.audioDetached||c.linkId)throw Error('Select an unlinked video with camera audio');
        let dest=result.find(t=>t.type==='audio'&&!t.locked && !t.clips.some(x=>last(x)>first(c)&&first(x)<last(c)));
        if(!dest){dest={id:makeId(),type:'audio',name:'Camera audio',muted:false,hidden:false,locked:false,volume:1,clips:[]};result.push(dest);}
        const audio=structuredClone(c);audio.id=makeId();audio.kind='audio';audio.linkId=c.linkId=makeId();c.audioDetached=true;
        delete audio.transitionIn;
        delete audio.managedGrade;
        delete c.mastering;
        dest.clips.push(audio);nextIds.push(c.id,audio.id);break;
      }
      default:throw Error('Unknown timeline operation');
    }
  }
  for(const track of captionTracks)requireCaptionLane(track,fps);
  return {tracks:result,ids:command==='delete'?[]:nextIds.length?nextIds:selected};
}
function interpolate(keys,fallback,time){
  return typeof curveValue==='function'?curveValue(keys,fallback,time):fallback;
}
if(typeof module!=='undefined')module.exports={editTimeline,captureTimelineClips,masteringEditGuard,masteringActive,captionFrameRange,requireCaptionLane,acceptsCaptionClip};
