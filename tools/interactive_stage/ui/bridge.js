'use strict';

// Adapted from Matter.js 0.20.0 examples/bridge.js (MIT, see vendor/matter.LICENSE.txt).
window.createBridge = function createBridge(engine, ctx, art, initialMode) {
  const { Bodies, Body, Composite, Composites, Constraint, Query } = Matter;
  const group = Body.nextGroup(true);
  engine.constraintIterations = 6;
  engine.gravity.scale = .00055;
  const deck = Composites.stack(0, 0, 16, 1, 0, 0, () =>
    Bodies.rectangle(0, 0, 38, 14, { collisionFilter: { group }, density:.004, frictionAir:.026, friction:.95 }));
  deck.bodies.forEach((body,i)=>Body.setPosition(body,{x:(i-7.5)*36, y:42*Math.sin(Math.PI*(i+.5)/16)}));
  Composites.chain(deck,.49,0,-.49,0,{length:1,stiffness:.97});
  const links = [...deck.constraints];
  const cargo = [];
  const broken = new Set();

  // Equivalent simply supported beam, unit loads. Contact chains carry stacks.
  // The game threshold is illustrative, not a structural safety calculation.
  const modes = {
    freeplay:'Tự do', teaching:'Học cùng Eris', experiment:'Thí nghiệm',
    cooperation:'Đồng đội', versus:'Đấu Eris', challenge:'Thử thách',
  };
  let mode, defend, saves, braces, fatigue, stress, weak, steady, cause, result, cooldown;
  let clock=0, peak=0, supported=new Set();
  function choose(key) {
    mode = Object.hasOwn(modes,key) ? key : 'freeplay';
    defend = ['cooperation','versus'].includes(mode);
    saves=0; steady=0; cooldown=0; result='playing';
  }
  choose(initialMode);
  braces=new Set(); fatigue=links.map(()=>0); stress=links.map(()=>0); weak=7; cause='none';
  const timed = () => ['cooperation','versus','challenge'].includes(mode);
  const goal = () => mode==='challenge'?10:8;
  // A splice plate distributes load over neighbouring segments.
  function capacity(i) {
    let limit=5.2;
    for(const j of braces) limit+=Math.max(0,3.8-Math.abs(i-j)*.68);
    return limit;
  }
  function measure() {
    supported=new Set(deck.bodies);
    const pairs=engine.pairs.list.filter(pair=>pair.isActive);
    for(let n=0;n<cargo.length;n++) {
      const size=supported.size;
      for(const {bodyA:a,bodyB:b} of pairs) {
        if(supported.has(a) && !b.isStatic) supported.add(b);
        if(supported.has(b) && !a.isStatic) supported.add(a);
      }
      if(size===supported.size) break;
    }
    const loads=cargo.filter(b=>supported.has(b) && !b.fallen && !b.isStatic);
    if(!broken.size) {
      stress=links.map((_,i)=>{
        const u=(i+1)/16;
        const moment=loads.reduce((sum,b)=>{
          const a=Math.max(0,Math.min(1,.5+b.position.x/578));
          return sum+b.units*4*Math.min(a,u)*(1-Math.max(a,u));
        },0);
        return moment/capacity(i);
      });
      weak=stress.indexOf(Math.max(...stress));
      peak=Math.max(peak,stress[weak]);
      for(let i=0;i<links.length;i++) {
        fatigue[i]=Math.max(0,fatigue[i]+(stress[i]>=1 ? 1 : -3));
      }
      const snapped=fatigue.findIndex(n=>n>=180);
      if(snapped>=0) cut(snapped,'overload');
    }
    const moving=cargo.some(b=>!b.fallen && (b.isStatic || b.speed>.65 || (!broken.size && !supported.has(b) && Math.abs(b.position.x)<290)));
    steady=moving || (!broken.size && stress[weak]>=1) ? 0 : steady+1;
    if(timed() && result==='playing') {
      if(broken.size || cargo.some(b=>b.fallen)) result=mode==='versus' && cause==='overload'?'user_win':'failed';
      else if(loads.length>=goal() && steady>=360) result=mode==='versus'?'eris_win':'success';
    }
  }
  function plan(checkCooldown=true) {
    if(!defend || saves>=2 || broken.size || stress[weak]<.78 || (checkCooldown && clock<cooldown) || result!=='playing') return;
    const value=b=>b.units*(1-Math.abs(b.position.x)/289);
    const pick=cargo.filter(b=>supported.has(b) && !b.isStatic && !b.fallen && Math.abs(b.position.x)<165 &&
      !cargo.some(c=>!c.fallen && c.position.y<b.position.y-30 && Math.abs(c.position.x-b.position.x)<46))
      .sort((a,b)=>value(b)-value(a))[0];
    if(!pick) return;
    const count=side=>cargo.filter(b=>!b.fallen && b.position.x*side>174).length;
    const side=count(-1)<=count(1)?-1:1;
    return {action:'place',target:'crate_'+(cargo.indexOf(pick)+1),x:side*244,y:-78};
  }
  function reflexDone(status) {
    if(status==='done') saves++;
    cooldown=clock+120;
  }
  function command(key) {
    if(Object.hasOwn(modes,key)) choose(key);
    else if(key==='defend' || key==='standby') defend=key==='defend';
    else if(key==='brace') {
      if(braces.size>=2 || broken.size || braces.has(weak)) return false;
      braces.add(weak);
      fatigue[weak]=0;
    }
    return true;
  }
  function hint() {
    const outcome={failed:'Hỏng cầu hoặc mất hàng · Sửa cầu để chơi lại',user_win:'Bạn thắng · Cầu đứt vì quá tải',
      eris_win:'Eris thắng · 8 thùng đứng vững',success:'Thành công · Cầu giữ tải đủ 3 giây'};
    if(outcome[result]) return outcome[result];
    if(broken.size) return (cause==='overload'?'Quá tải':'Đã tháo khớp')+' · Quan sát rồi bấm Sửa cầu';
    if(stress[weak]>=.78) return 'Khớp '+(weak+1)+' · '+Math.round(100*stress[weak])+'% tải · '+(mode==='versus'?'Dồn thêm vào giữa!':'Kéo thùng ra mép!');
    if(mode==='versus') return 'Thêm thùng ×3 cho cầu gãy trước khi 8 thùng trụ 3 giây · Eris còn '+(defend?2-saves:0)+' lượt cứu';
    if(timed()) return 'Giữ '+goal()+' thùng trong 3 giây · '+(mode==='cooperation'?'Cùng Eris chia tải':'Kéo ra mép, gia cố khớp yếu');
    if(mode==='teaching') return 'Kéo thùng từ giữa ra mép · So sánh tải khớp trước và sau';
    if(mode==='experiment') return 'Thử thùng ×3 · Theo dõi tải cực đại '+Math.round(peak*100)+'%';
    return 'Kéo thùng, thêm tải hoặc chạm một khớp để tháo';
  }

  const splashes = [];
  for(const side of [-1,1]) {
    Composite.add(engine.world, [
      Bodies.rectangle(side*791,500,1000,1000,{isStatic:true}),
      Constraint.create({pointA:{x:side*289,y:0}, bodyB:deck.bodies[side<0?0:15],
        pointB:{x:side*19,y:0}, length:1,stiffness:1}),
    ]);
  }
  Composite.add(engine.world,deck);

  function drop(x=([0,-115,115,-180,180,-60,60][cargo.length%7]), units=1) {
    if(cargo.length>=12) return;
    const y=Math.min(-96,...cargo.filter(c=>Math.abs(c.position.x-x)<48).map(c=>c.position.y-51));
    const box=Bodies.rectangle(x,y,46,46,{chamfer:{radius:2},friction:.87,density:.0012*units});
    box.units=units;
    steady=0;
    cargo.push(box);
    Composite.add(engine.world,box);
  }
  drop(-120);drop(65);drop(115);

  function cut(index=7, reason="manual") {
    if(broken.has(index)) return;
    Composite.remove(deck,links[index]);
    broken.add(index);
    cause=reason; steady=0;
  }
  function objects() {
    const result={};
    cargo.forEach((box,i)=>{ if (!box.fallen) result['crate_'+(i+1)]=box; });
    links.forEach((link,i)=>{
      if (broken.has(i)) return;
      const u=deck.bodies[i].position,v=deck.bodies[i+1].position;
      result['joint_'+(i+1)]={position:{x:(u.x+v.x)/2,y:(u.y+v.y)/2}};
    });
    return result;
  }
  function at(p) {
    const box=Query.point(cargo,p).find(body=>!body.fallen);
    if(box) return 'crate_'+(cargo.indexOf(box)+1);
    const index=deck.bodies.indexOf(Query.point(deck.bodies,p)[0]);
    if(index<0) return null;
    const joint=Math.min(14,index);
    return broken.has(joint) ? null : 'joint_'+(joint+1);
  }
  function tick() {
    for(const splash of splashes) splash.age++;
    while(splashes[0]?.age>120) splashes.shift();
    const fallen=cargo.filter(box=>box.fallen).length;
    for (const body of [...cargo,...deck.bodies]) {
      if(body.position.y>155) {
        if(cargo.includes(body) && !body.fallen) {
          body.fallen=true;
          splashes.push({x:body.position.x,age:0});
          Composite.remove(engine.world,body);
        } else if(!body.fallen) {
          Body.applyForce(body,body.position,{x:0,y:-body.mass*.0004});
          Body.setVelocity(body,Matter.Vector.mult(body.velocity,.9));
        }
      }
    }
    const before=broken.size, previous=result;
    clock++; measure();
    return previous!==result || before!==broken.size || cargo.filter(box=>box.fallen).length!==fallen;
  }
  function sample(){
    return {mode, result, cause, defend, saves, braces:[...braces].map(i=>i+1), weights:cargo.map(b=>b.units),
      stress_pct:broken.size?0:Math.round(stress[weak]*100), peak_pct:Math.round(peak*100), weakest:broken.size?0:weak+1,
      settled:steady>=90 && !plan(false) && !(timed() && result==='playing' && cargo.length>=goal() && !broken.size && cargo.every(b=>supported.has(b))),
      stable_ms:Math.min(3000,Math.round(steady*1000/120)), goal:timed()?goal():0,
      cargo:cargo.length, fallen:cargo.filter(c=>c.fallen).length, broken:broken.size,
      sag_percent:broken.size ? 0 : +((Math.max(0,...deck.bodies.map(p=>p.position.y))/578)*100).toFixed(1)};
  }
  function snapshot(){
    return {mode,defend,saves,braces:[...braces],fatigue:[...fatigue],cause,result,peak,stress:[...stress],weak,steady,cuts:[...broken], bodies:[...deck.bodies,...cargo].map(b=>({
      position:{...b.position}, velocity:{...b.velocity}, angle:b.angle, spin:b.angularVelocity, fallen:b.fallen,units:b.units,
    }))};
  }
  function load(state) {
    while(deck.bodies.length+cargo.length<state.bodies.length) drop(0,state.bodies[deck.bodies.length+cargo.length].units);
    state.cuts.forEach(i=>cut(i,state.cause));
    ({mode,defend,saves,fatigue,cause,result,peak,stress,weak,steady}=state);
    braces=new Set(state.braces);
    [...deck.bodies,...cargo].forEach((b,i)=>{
      const s=state.bodies[i];
      Body.setPosition(b,s.position);Body.setVelocity(b,s.velocity);
      Body.setAngle(b,s.angle);Body.setAngularVelocity(b,s.spin);
      if(s.fallen) { b.fallen=true;Composite.remove(engine.world,b); }
    });
  }
  function cliff(side,width) {
    ctx.save();ctx.scale(side,1);
    const right=Math.max(width+10,480);
    art.polygon(ctx,'#243039',291,0,right,-5,right,600,330,600,320,118,297,82);
    art.polygon(ctx,'#484048',291,2,351,0,309,70,302,81);
    art.polygon(ctx,'#675452',355,0,387,0,319,106);
    for(let x=325;x<right;x+=19) art.pine(ctx,x,2,58+45*Math.sin(x*51+side*17),'#1b333a');
    for(let x=361;x<right;x+=29) art.pine(ctx,x,2,102+69*Math.sin(x*6+side),'#12262c');
    ctx.fillStyle='#795342';ctx.fillRect(285,-5,right-285,16);
    ctx.fillStyle='#db995c';ctx.fillRect(285,-6,right-285,4);
    ctx.fillStyle='#251f24';ctx.fillRect(293,-48,7,58);
    ctx.fillStyle='#f9ba66';ctx.fillRect(292,-52,9,8);
    ctx.restore();
  }
  function draw(width) {
    cliff(-1,width);cliff(1,width);
    const rect=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h);};
    const line=(x,y,u,v,c,size)=>{ctx.strokeStyle=c;ctx.lineWidth=size;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(u,v);ctx.stroke();};
    let prev={x:-296,y:-37};
    deck.bodies.forEach((body,i)=>{
      const p=body.position, end={x:p.x+Math.sin(body.angle)*36,y:p.y-Math.cos(body.angle)*36};
      if(!broken.has(i-1)) line(prev.x,prev.y,end.x,end.y,'#241f20',3);
      prev=end;
      if(i===15) line(end.x,end.y,296,-37,'#241f20',3);
      const heat=broken.size?0:stress[i] || 0;
      ctx.save();ctx.translate(p.x,p.y+(heat>=1?1.7*Math.sin(clock*.48):0));ctx.rotate(body.angle);
      rect(-2,-37,4,39,'#413031');
      rect(-19,-7,38,14,'#452c25');
      rect(-18,-7,36,10,i%2?'#b56b3b':'#955335');
      rect(-18,-7,36,3,heat>=1?'#ff423b':heat>.78?'#ff8c26':'#efae61');
      if(capacity(i)>5.2) rect(-17,6,35,3,'#6cbfac');
      if(braces.has(i)) rect(8,-10,16,21,'#59c4b2');
      if(heat>.75) {
        ctx.shadowBlur=12;ctx.shadowColor='#ff5823';
        rect(12,-6,12,12,heat>=1?'#ff4937':'#ffb84e');
        ctx.shadowBlur=0;
        if(heat>=1) rect(-16,10,34*fatigue[i]/180,4,'#ff6149');
      }
      rect(-15,-2,3,3,'#372326');rect(12,-2,3,3,'#372326');
      ctx.restore();
    });
    for (const box of cargo) {
      if (box.fallen) continue;
      ctx.save();ctx.translate(box.position.x,box.position.y);ctx.rotate(box.angle);
      rect(-23,-23,46,46,'#60391f');rect(-21,-21,42,42,'#ebb064');
      rect(-17,-17,34,34,'#9d5731');
      for(let i=-16;i<17;i+=8)rect(i,-16,6,32,'#be7639');
      for(const side of [-1,1]) line(-17,side*17,17,-side*17,'#f1bd70',4);
      if(box.units>1) {
        rect(-21,-21,42,42,'#393946');rect(-19,-19,38,38,'#655464');
        ctx.fillStyle='#ffe3aa';ctx.font='bold 21px sans-serif';ctx.textAlign='center';ctx.fillText('×3',0,7);
      }
      for(const x of [-20,18])for(const y of [-20,18])rect(x,y,2,2,'#602d1b');
      ctx.restore();
    }
    rect(-width,155,width*2,500,'#21414e65');
    for (const {x,age} of splashes) {
      ctx.save();
      ctx.globalAlpha=1-age/120;
      ctx.strokeStyle='#c0ede2';ctx.lineWidth=2;
      ctx.beginPath();ctx.ellipse(x,155,age*.62,age*.08,0,0,Math.PI*2);ctx.stroke();
      for(let i=-3;i<=3;i++) {
        const y=155-(1.65-Math.abs(i)*.18)*age+.02*age*age;
        if(y<155)rect(x+i*age*.21,y,2,5,'#c0ede2');
      }
      ctx.restore();
    }
  }
  return {modes,command,hint,plan,reflexDone,drop,cut,at,draw,sample,snapshot,load,tick,objects,centerBroken:()=>broken.has(7)};
};
