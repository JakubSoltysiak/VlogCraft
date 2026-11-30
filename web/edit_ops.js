/* All operations edit a private copy. A rejected edit leaves the caller's timeline intact. */
function editTimeline(tracks, assetList, fps, ids, command, args={}, makeId=()=>crypto.randomUUID().replaceAll('-','')) {
  const result=structuredClone(tracks);
  const assets=new Map(assetList.map(a=>[a.id,a]));
  const entries=result.flatMap(track=>track.clips.map(clip=>({track,clip})));
  const chosen=new Set(ids);
  const links=new Set(entries.filter(e=>chosen.has(e.clip.id)&&e.clip.linkId).map(e=>e.clip.linkId));
  const selection=entries.filter(e=>chosen.has(e.clip.id)||links.has(e.clip.linkId));
  const selected=selection.map(e=>e.clip.id);
  const frame=t=>Math.round(t*fps), seconds=n=>n/fps;
  const first=c=>frame(c.position), last=c=>frame(c.position+(c.end-c.start)/c.speed);
  const n=args.frames??0;
  if(!Number.isSafeInteger(n))throw Error('Enter a whole number of sequence frames');
  function unlocked(t,c){
    if(c?.kind==='sequence' && !['move','delete','duplicate'].includes(command))throw Error('Expand the sequence to edit its source ranges');
    if(t.locked||c?.locked)throw Error('The edit touches a locked clip or track');
  }
  function validate(c){
    if(![c.position,c.start,c.end,c.speed].every(Number.isFinite)||c.speed<=0||
      first(c)<0||last(c)<=first(c)||c.start< -1e-9)throw Error('At least one frame of media must remain');
    const a=assets.get(c.assetId);
    if(a && a.kind!=='image' && c.end>a.duration+1e-7)throw Error('The edit exceeds the source handle');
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
  function split(t,c,at,linkMap,exact=false){
    if(at<=first(c)||at>=last(c))throw Error('Place the playhead inside each selected clip');
    const tail=structuredClone(c);tail.id=makeId();
    delete tail.transitionIn;
    for(const adjacent of t.clips)if(adjacent.transitionIn?.from===c.id)adjacent.transitionIn.from=tail.id;
    left(tail,at,exact);right(c,at,exact);c.fadeOut=0;tail.fadeIn=0;
    if(exact)delete tail.wipe;
    if(c.linkId){
      if(!linkMap.has(c.linkId))linkMap.set(c.linkId,makeId());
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
  if(['append','place','insert','overwrite'].includes(command)){
    const track=result.find(t=>t.id===args.trackId);if(!track)throw Error('Choose a destination track');
    unlocked(track);
    const fresh=structuredClone(args.clip);
    const at=command==='append'?track.clips.reduce((max,clip)=>Math.max(max,last(clip)),0):args.at;
    if(!Number.isSafeInteger(at)||at<0)throw Error('Invalid insertion frame');
    available(fresh,track);
    fresh.position=seconds(at);validate(fresh);
    const end=last(fresh),span=end-at;
    if(command==='insert'){
      const insertions=new Map(),groups=new Map(),linkMap=new Map();
      for(const entry of entries){
        const {clip}=entry;
        if(clip.linkId){
          if(!groups.has(clip.linkId))groups.set(clip.linkId,[]);
          groups.get(clip.linkId).push(entry);
        }
        if(entry.track===track&&last(clip)>at)insertions.set(entry,first(clip)<at?'split':'move');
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
      const changed=new Map([[track,new Set([fresh.id])]]);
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
          const tail=split(t,c,at,linkMap,true);
          tail.position=seconds(end);
          affected.add(tail.id);
        }else c.position+=seconds(span);
      }
      track.clips.push(fresh);
      for(const [t,affected] of changed)checkRippleTrack(t,affected);
      return {tracks:result,ids:[fresh.id],changed:new Map([...changed].map(([t,set])=>[t.id,set]))};
    }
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
    track.clips.push(fresh);return {tracks:result,ids:[fresh.id]};
  }
  function available(c,t){
    if(c.kind==='title'&&t.type==='video')return;
    const asset=assets.get(c.assetId);
    if(!asset||asset.missing||args.removed?.has(c.assetId))throw Error('Restore or relink the source media before editing here');
    if(t.type==='audio'?(c.kind!=='audio'||!asset.hasAudio):c.kind!==asset.kind||!['video','image'].includes(c.kind))
      throw Error('That media does not have a compatible stream for this track');
  }
  function checkRippleTrack(track, affected){
    const clips=[...track.clips].sort((a,b)=>first(a)-first(b));
    let endOfAny=0,endOfChanged=0;
    for(const c of clips){
      const changed=affected.has(c.id),start=first(c),end=last(c);
      if(start<(changed?endOfAny:endOfChanged))
        throw Error('Ripple insert would overlap clips on '+(track.name||'the destination track'));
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
        throw Error('Ripple insert would break a transition or its source handles. Choose another insertion point.');
    }
  }
  if(!selection.length)throw Error('Select a timeline clip');
  for(const {track,clip} of selection)unlocked(track,clip);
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
        dest.clips.push(audio);nextIds.push(c.id,audio.id);break;
      }
      default:throw Error('Unknown timeline operation');
    }
  }
  return {tracks:result,ids:command==='delete'?[]:nextIds.length?nextIds:selected};
}
function interpolate(keys,fallback,time){
  return typeof curveValue==='function'?curveValue(keys,fallback,time):fallback;
}
if(typeof module!=='undefined')module.exports={editTimeline};
