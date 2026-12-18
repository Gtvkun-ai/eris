'use strict';

// Each run has one Eris pointer. Screen pixels are used only for painting.
window.createLabHands = function createLabHands(api) {
  const { ctx, user, objects, scene } = api;
  const eris = { xy:null, hover:null, holding:null };
  const distance = (a,b) => Math.hypot(a.x-b.x, a.y-b.y);
  let queue=[], job=null, fadeAt=0, releaseAt=0;
  const clock = () => performance.now();
  const locate = name => name && objects()[name]?.position;
  function state() {
    const entries = Object.entries(objects());
    const xy = p => p ? [Math.round(p.x),Math.round(p.y)] : null;
    const cursor = actor => ({
      xy:xy(actor.xy), hover:locate(actor.hover) ? actor.hover : null,
      holding:locate(actor.holding) ? actor.holding : null,
    });
    return { objects:Object.fromEntries(entries.map(([k,v])=>[k,xy(v.position)])),
      user:cursor(user), eris:cursor(eris) };
  }

  function letGo() {
    if (eris.holding) api.release(eris.holding);
    eris.holding=null;
    releaseAt=0;
  }

  function finish(status='done') {
    const cmd=queue.shift();
    job=null;
    fadeAt=clock()+1800;
    api.done(cmd,status);
  }

  function interrupt(status='cancelled') {
    letGo();
    eris.hover=null;
    fadeAt=clock();
    // Once the premise of a gesture changes, don't play its queued follow-ups.
    if (queue.length) {
      queue=[queue.at(-1)];
      finish(status);
    }
  }

  function accept(commands) {
    if(queue[0]?.local) {
      if(!commands.length) return;
      interrupt();
    }
    queue=commands;
    const cancel=queue.findLastIndex(cmd=>cmd.action==='cancel');
    if (cancel>=0) {
      const after=queue.slice(cancel+1);
      queue=[queue[cancel]];
      interrupt();
      queue=after;
    }
  }

  function leg(kind, to, seconds) {
    job={kind,to,from:{...eris.xy},seconds,elapsed:0};
    fadeAt=Infinity;
    eris.hover=null;
  }
  function carry(cmd) {
    const to={x:cmd.x,y:cmd.y};
    leg('carry',to,Math.min(1.5,.65+distance(eris.xy,to)/430));
  }
  function begin(cmd) {
    const {action,target}=cmd;
    api.progress(action,target || eris.holding);
    if (action==='release') {
      if (!eris.holding) return finish('empty');
      if (target && target!==eris.holding) return finish('changed');
      letGo();
      return finish();
    }
    if (action==='move') {
      if (!eris.holding) return finish('empty');
      if (target && target!==eris.holding) return finish('changed');
      return carry(cmd);
    }
    if (['point','grab','place'].includes(action)) {
      const at=locate(target);
      if (!at) return finish('missing');
      if (action!=='point' && user.holding===target) return interrupt('taken');
      if (eris.holding) {
        if (target!==eris.holding) return finish('blocked');
        return action==='place' ? carry(cmd) : finish();
      }
      eris.xy ??= {x:70,y:-105};
      return leg('approach',target,Math.min(1,.38+distance(eris.xy,at)/580));
    }
    const independent = ['pause','resume','drop','cut'].includes(action);
    if (!independent && user.holding) return interrupt('blocked');
    if (!independent) letGo();
    if (action==='cut' && !locate(target || 'joint_8')) return finish('missing');
    if (['drop','heavy_drop'].includes(action) && api.sample().cargo>=12) return finish('blocked');
    if (action==='undo' && !api.sample().can_undo) return finish('empty');
    const ok=api.act(action,false,target ? Number(target.slice(6))-1 : undefined);
    finish(ok===false?'blocked':'done');
  }

  function step(dt) {
    if (eris.holding && !job && !queue.length && clock()>releaseAt) {
      letGo();
      fadeAt=clock();
      api.expired();
    }
    if (!job && !queue.length) {
      if (eris.hover && locate(eris.hover)) eris.xy={...locate(eris.hover)};
      if (!eris.holding && clock()>fadeAt+350) eris.xy=eris.hover=null;
      return;
    }
    const cmd=queue[0];
    if (!job) return begin(cmd);
    const approaching=job.kind==='approach';
    const dest=approaching ? locate(job.to) : job.to;
    if (!dest) return finish('missing');
    if (cmd.action!=='point' && user.holding && (cmd.target || eris.holding)===user.holding)
      return interrupt('taken');
    job.elapsed+=dt;
    const t=Math.min(1,job.elapsed/job.seconds), u=t*t*(3-2*t);
    const p={x:job.from.x+(dest.x-job.from.x)*u,y:job.from.y+(dest.y-job.from.y)*u};
    if (!approaching) {
      // Lift before crossing the deck. Yield if the learner moves into our path.
      if (scene==='orbit') {
        // Take the short arc around the planet, including for opposite endpoints.
        const a=Math.atan2(job.from.y,job.from.x), b=Math.atan2(dest.y,dest.x);
        const angle=a+Math.atan2(Math.sin(b-a),Math.cos(b-a))*u;
        const r=Math.hypot(job.from.x,job.from.y)*(1-u)+Math.hypot(dest.x,dest.y)*u;
        p.x=r*Math.cos(angle);p.y=r*Math.sin(angle);
      }
      if (scene==='bridge') {
        p.y=Math.max(-200,p.y-Math.sin(u*Math.PI)*Math.min(145,Math.abs(dest.x-job.from.x)*.78));
        const other=locate(user.holding);
        if (other && distance(p,other)<60) {
          if (t>.85 || other.y < -138) return interrupt('blocked');
          p.y=Math.min(p.y,other.y-60);
        }
      }
      eris.xy=api.move(eris.holding,p);
      if (t<1) return;
      const reached=distance(eris.xy,dest)<1;
      if (cmd.action==='place') letGo();
      else releaseAt=clock()+12000;
      return finish(reached?'done':'blocked');
    }
    eris.xy=p;
    if (t<1) return;
    eris.hover=cmd.target;
    if (cmd.action==='point') return finish();
    api.save();
    api.hold(cmd.target);
    eris.holding=cmd.target;
    releaseAt=clock()+12000;
    if (cmd.action==='place') return carry(cmd);
    finish();
  }

  function paint(origin,scale,w,h) {
    const screen=p=>({x:origin.x+p.x*scale,y:origin.y+p.y*scale});
    function ring(name,color) {
      const pos=locate(name);
      if (!pos) return;
      const {x,y}=screen(pos);
      const size=name.startsWith('joint') ? 10 : name==='satellite' ? 22 : 33;
      ctx.beginPath(); ctx.arc(x,y,Math.max(11,size*scale)+4,0,Math.PI*2);
      ctx.strokeStyle=color; ctx.lineWidth=1.8;ctx.stroke();
    }
    ctx.save();
    ring(user.holding || user.hover,'#ffe0a0');
    if (user.holding && locate(user.holding)) {
      const {x,y}=screen(locate(user.holding));
      const left=x>75 ? x-67 : x+12, top=y>46 ? y-42 : y+18;
      ctx.fillStyle='#ffe0a0';
      ctx.beginPath();ctx.roundRect(left,top,55,23,7);ctx.fill();
      ctx.fillStyle='#382416';ctx.font='bold 13px Segoe UI';ctx.textAlign='center';
      ctx.fillText('Bạn',left+27,top+16);
    }
    if (eris.xy) {
      const {x,y}=screen(eris.xy);
      const color='#95f4df';
      ctx.globalAlpha=eris.holding ? 1 : Math.max(0,1-(clock()-fadeAt)/350);
      ring(eris.holding || eris.hover,color);
      ctx.translate(x,y);
      ctx.shadowColor='#07181990';ctx.shadowBlur=6;
      ctx.fillStyle=color;ctx.strokeStyle='#102f30';ctx.lineWidth=1.5;ctx.lineJoin='round';
      ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(6,22);ctx.lineTo(11,12);ctx.lineTo(21,8);ctx.closePath();
      ctx.fill();ctx.stroke();
      const left=x>w-85 ? -68 : 14, top=y>h-48 ? -28 : 15;
      ctx.beginPath();ctx.roundRect(left,top,55,23,7);ctx.fill();ctx.shadowBlur=0;
      ctx.fillStyle='#123530';ctx.font='bold 13px Segoe UI';ctx.textAlign='center';
      ctx.fillText('Eris',left+27,top+16);
    }
    ctx.restore();
  }
  function reflex(cmd) {
    if(cmd && !queue.length && !job && !eris.holding && !user.holding) queue=[{...cmd,local:true}];
  }
  return {state,step,paint,accept,interrupt,eris,reflex,active:()=>!!job,
    targeting:id=>eris.holding===id || (queue[0]?.target===id && queue[0]?.action!=='point')};
};
