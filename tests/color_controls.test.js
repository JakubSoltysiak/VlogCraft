const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function fixture(values){
 const nodes=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,{value:String(v),valueAsNumber:Number(v)}]));
 const context=vm.createContext({$:id=>nodes[id],Number,Error,structuredClone});vm.runInContext(fs.readFileSync('web/color.js','utf8'),context);return context;
}
test('unknown static mastering/content-light values are omitted, not fabricated',()=>{
 const c=fixture({colorOutput:'hdr10',sdrWhiteNits:100,masteringGamut:'unknown',maxCLL:'',maxFALL:''});
 const result=JSON.parse(JSON.stringify(c.colorOutputFromControls()));
 assert.equal(result.output,'hdr10');assert.equal(result.workingSpace,'linear-rec2020-100nits');assert.equal(result.mastering,undefined);assert.equal(result.maxCLL,undefined);
});
test('chosen mastering display and light declarations remain distinct from source tags',()=>{
 const c=fixture({colorOutput:'hdr10',sdrWhiteNits:203,masteringGamut:'p3',masteringMin:.005,masteringMax:1000,maxCLL:900,maxFALL:200});
 const r=JSON.parse(JSON.stringify(c.colorOutputFromControls()));assert.deepEqual(r.mastering.primaries[0],[.68,.32]);assert.equal(r.maxCLL,900);assert.equal(r.sdrWhiteNits,203);
});
test('legacy SDR selection adds no managed color contract',()=>{
 assert.equal(fixture({colorOutput:'legacy'}).colorOutputFromControls(),null);
});
test('failed project publication keeps color edit, undo and recovery draft consistent',async()=>{
 const c=fixture({colorOutput:'legacy',sdrWhiteNits:100,masteringGamut:'unknown',masteringMin:.005,masteringMax:1000,maxCLL:'',maxFALL:'',applyColorSetup:'',colorDeliveryNote:'',playbackEngine:'interactive'});
 c.state={output:{encoder:'libx265'}};c.undoStack=[];let durableDraft=null,warnings=[];
 c.request=async(path,method,body)=>({color:body.color});
 c.snapshot=()=>c.undoStack.push(structuredClone(c.state.output));c.save=()=>{durableDraft=structuredClone(c.state.output);};
 c.flushSave=async()=>{throw Error('Injected storage publication failure');};c.toast=(message,warning)=>warnings.push({message,warning});
 c.initColorControls();c.$('colorOutput').value='hdr10';await c.$('applyColorSetup').onclick();
 assert.equal(c.state.output.color?.output,'hdr10');assert.equal(c.undoStack.length,1);assert.deepEqual(JSON.parse(JSON.stringify(c.state.output)),durableDraft);assert.equal(warnings.at(-1).warning,true);
});

test('managed HDR shows CRF and preserves the saved bitrate when returning to SDR', () => {
 const label = {};
 const nodes = {
  colorOutput: {value:'hdr10'}, encoderChoice: {value:'libx265'},
  exportWorkflow: {value:'render'}, cpuExportPreset: {}, cpuExportQuality: {},
  exportBitrateNote: {}, managedGradeExportNote: {}, outputBitrate: {valueAsNumber:60, closest:() => label}
 };
 const ctx = vm.createContext({$:id => nodes[id], localStorage:{getItem:() => null}, managedGradeMonitor:false});
 vm.runInContext(fs.readFileSync('web/studio.js','utf8'), ctx);
 ctx.updateEncoderControls();
 assert.equal(label.hidden, true);
 assert.equal(nodes.cpuExportQuality.hidden, false);
 assert.match(nodes.exportBitrateNote.textContent, /CRF/);
 nodes.colorOutput.value = 'legacy';
 ctx.updateEncoderControls();
 assert.equal(label.hidden, false);
 assert.equal(nodes.outputBitrate.valueAsNumber, 60);
 assert.equal(nodes.cpuExportQuality.hidden, true);
});
