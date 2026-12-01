"""Verify game controls remain synchronized during playback and answer updates.

A small DOM harness exercises asynchronous clicks without starting a renderer.
"""

from test_browser_recovery import run_node


def test_playback_pending_state_and_cross_view_concealment():
    run_node(r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const buttons=['previous','toggle','next'].map(action=>({disabled:false,attrs:{},handlers:{},dataset:{playbackAction:action},
 setAttribute(k,v){this.attrs[k]=v},addEventListener(k,v){this.handlers[k]=v}}));
const [previousButton,toggleButton,nextButton]=buttons;
const icons=Object.fromEntries(['play','pause'].map(action=>[action,{
 hidden:false,toggleAttribute(_key,value){this.hidden=value}
}]));
toggleButton.querySelector=query=>query.includes('"play"')?icons.play:icons.pause;
const status={textContent:''},details={};
const elements={playbackControlStatus:status,playButton:toggleButton,previousButton};
const selectors=['background','event','earthquake','background','event','earthquake'].map((kind,i)=>{
 details[i]={hidden:false};
 return {inputs:[{value:'reveal',checked:true},{value:'hide',checked:false}],dataset:{statusVisibility:kind},handlers:{},
 querySelectorAll(){return this.inputs},
 addEventListener(k,v){this.handlers[k]=v},getAttribute(){return i},
 closest(){return {removeAttribute(){}}}};
});
let starts=0,stops=0,release;
const startActions=[];
const scope=vm.createContext({document:{
 getElementById:id=>elements[id]??details[id],
 querySelectorAll:query=>query==='[data-playback-action]'?buttons:selectors},
 updateStatus:()=>{},uiText:text=>text,
 startPlayback:async(step)=>{starts++;startActions.push(step);await new Promise(resolve=>release=resolve);scope.gaiascapesControls.setPlaying(true,step==='next');return true},
 stopPlayback:async()=>{stops++;scope.gaiascapesControls.setPlaying(false,false)},
});
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),scope);
(async()=>{
 assert.equal(toggleButton.attrs['aria-label'],'Play Gaiascapes');
 assert.equal(toggleButton.title,'Play');
 assert.equal(icons.play.hidden,false);
 assert.equal(icons.pause.hidden,true);
 assert.equal(previousButton.disabled,true);
 await previousButton.handlers.click();
 const click=toggleButton.handlers.click();
 assert.equal(toggleButton.attrs['aria-disabled'],'true');
 await toggleButton.handlers.click();
 assert.equal(starts,1);
 scope.gaiascapesControls.setPlaying(false,true); // Polling cannot unlock pending operation.
 assert.equal(previousButton.attrs['aria-disabled'],'true');
 release();await click;
 assert.equal(toggleButton.attrs['aria-disabled'],'false');
 assert.equal(toggleButton.attrs['aria-label'],'Pause Gaiascapes');
 assert.equal(toggleButton.title,'Pause');
 assert.equal(icons.play.hidden,true);
 assert.equal(icons.pause.hidden,false);
 await toggleButton.handlers.click();assert.equal(stops,1);
 assert.equal(toggleButton.attrs['aria-label'],'Play Gaiascapes');
 const advance=nextButton.handlers.click();
 assert.equal(nextButton.attrs['aria-disabled'],'true');
 assert.equal(status.textContent,'Loading next recording…');
 release();await advance;
 assert.equal(previousButton.disabled,false);
 const goBack=previousButton.handlers.click();
 assert.equal(status.textContent,'Loading previous recording…');
 release();await goBack;
 assert.deepEqual(startActions,[null,'next','previous']);
 assert.equal(stops,1);
 assert.equal(toggleButton.attrs['aria-label'],'Pause Gaiascapes');
 scope.gaiascapesControls.setPlaying(true,false,true);
 assert.equal(nextButton.disabled,false);
 assert.equal(nextButton.attrs['aria-label'],'Play next sound');
 const shuffle=nextButton.handlers.click();
 assert.equal(status.textContent,'Loading next sound…');
 release();await shuffle;
 selectors[0].handlers.change({target:{value:'hide'}});
 assert.equal(details[0].hidden,true);assert.equal(details[3].hidden,true);
 assert.equal(selectors[3].inputs[1].checked,true);assert.equal(selectors[3].inputs[0].checked,false);assert.equal(details[1].hidden,false);
 selectors[3].handlers.change({target:{value:'reveal'}});
 assert.equal(details[0].hidden,false);assert.equal(selectors[0].inputs[0].checked,true);assert.equal(selectors[0].inputs[1].checked,false);
})().catch(error=>{console.error(error);process.exitCode=1});
''', 'game-controls.js')
