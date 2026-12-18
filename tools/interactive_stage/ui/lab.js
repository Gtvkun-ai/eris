'use strict';

// Local, fixed-step simulations. Only measurements and discrete commands cross the MCP bridge.
window.createPhysicsLab = function createPhysicsLab(canvas, telemetry, pauseButton) {
  const { Bodies, Body, Engine, Composite, Vector } = Matter;
  const ctx = canvas.getContext('2d');
  const tools = document.getElementById('labTools');
  const STEP = 1000 / 120;
  const R = 125;
  const MU = R ** 3 * (2 * Math.PI / 10000) ** 2; // world pixels³ / ms²
  const circular = r => Math.sqrt(MU / r) * (1000 / 60);
  const round = n => +n.toFixed(3);
  const art = window.createLabArt(ctx);
  const amber = '#ffcc76';
  let isBridge, bridge, wreck, mode, picker, audio, warning=false, snapped=false;
  const reaction=document.createElement('output');
  reaction.className='lab-reaction';
  reaction.hidden=true;
  canvas.parentElement.append(reaction);
  let reactionTimer;
  function react(text) {
    clearTimeout(reactionTimer);
    reaction.textContent='Eris · '+text;
    reaction.hidden=false;
    reactionTimer=setTimeout(()=>reaction.hidden=true,1600);
  }
  const subtitle=document.getElementById('stageSubtitle');
  function unlockSound() {
    if(!run || !isBridge || !window.AudioContext) return;
    audio ??= new AudioContext();
    if(audio.state==='suspended') audio.resume().catch(()=>{});
  }
  document.addEventListener('pointerdown',unlockSound);
  function creak(snap) {
    if(audio?.state!=='running') return;
    const tone=audio.createOscillator(), gain=audio.createGain(), t=audio.currentTime;
    tone.type='triangle';
    tone.frequency.setValueAtTime(snap?390:140,t);
    tone.frequency.exponentialRampToValueAtTime(snap?36:260,t+.18);
    gain.gain.setValueAtTime(.07,t);gain.gain.exponentialRampToValueAtTime(.001,t+.26);
    tone.connect(gain).connect(audio.destination);tone.start();tone.stop(t+.27);
  }
  const labels = {
    point:'Chỉ vào vật', grab:'Cầm vật', move:'Di chuyển', place:'Đặt vật', release:'Thả vật',
    heavy_drop:'Thùng ×3', brace:'Gia cố', repair:'Sửa cầu', defend:'Bảo vệ', standby:'Đứng xem',
    swing:'Thả tạ', drop: 'Thêm tải', cut: 'Tháo khớp', boost: 'Tăng 20%', brake: 'Giảm 20%', gravity_off: 'Tắt lực hút', gravity_on: 'Bật lực hút',
    rescue: 'Cứu quỹ đạo', undo: 'Hoàn tác', launch: 'Phóng xe A', heavy: 'Xe B ×3',
    equal: 'Hai xe bằng nhau', elastic: 'Đàn hồi', inelastic: 'Va chạm mềm',
    pause: 'Tạm dừng', resume: 'Tiếp tục', reset: 'Đặt lại', drag: 'Kéo vệ tinh',
  };
  let engine, a, b, orbit, run, ack, output, paused, gravity, crashed, collided;
  let trail = [], history = [], drag = null, origin, scale, elapsed, lastReport, lastPaint;
  let posts = Promise.resolve();

  const user = {xy:null,hover:null,holding:null};
  let hands, holdSince=0, needsReport=false, hoverPosition=null;

  function objects() {
    if (wreck) return wreck.objects();
    if (isBridge) return bridge.objects();
    return orbit ? {planet:a,satellite:b} : {car_a:a,car_b:b};
  }
  function hold(id) {
    if(wreck) return wreck.hold();
    if (isBridge) Body.setStatic(objects()[id],true);
  }
  function release(id) {
    if(wreck) return wreck.release();
    const body=objects()[id];
    if (isBridge && body) Body.setStatic(body,false);
  }
  function move(id,p) {
    if(wreck) return wreck.move(id,p);
    const body=objects()[id];
    let dest;
    if (isBridge) {
      dest={x:Math.max(-265,Math.min(265,p.x)),y:Math.max(-200,Math.min(125,p.y))};
    } else if (orbit) {
      const r=Vector.magnitude(p);
      dest=r ? Vector.mult(p,Math.max(38,Math.min(500,r))/r) : body.position;
      crashed=false;
      trail=[];
    } else {
      dest={x:body===a ? Math.max(-260,Math.min(b.position.x-52,p.x))
        : Math.min(260,Math.max(a.position.x+52,p.x)),y:0};
    }
    Body.setPosition(body,dest);
    return {...body.position};
  }
  function at(p) {
    if(wreck) return wreck.at(p);
    if (isBridge) return bridge.at(p);
    if (orbit) {
      if (Vector.magnitude(Vector.sub(p,b.position))*scale<=28) return 'satellite';
      return Vector.magnitude(p)<=30 ? 'planet' : null;
    }
    if (Math.abs(p.y)>25) return null;
    if (Math.abs(p.x-a.position.x)<=26) return 'car_a';
    return Math.abs(p.x-b.position.x)<=26 ? 'car_b' : null;
  }
  function createHands(scene) {
    Object.assign(user,{xy:null,hover:null,holding:null});
    hoverPosition=null;
    holdSince=0;
    const names={ball:'quả tạ',planet:'hành tinh',satellite:'vệ tinh',car_a:'xe A',car_b:'xe B'};
    const describe=id=>names[id] || id?.replace('crate_', 'thùng ').replace('joint_', 'khớp ');
    return window.createLabHands({
      ctx,user,scene,objects,save,sample,hold,move,release,act,
      progress(action,id) {
        if (id) output.textContent='Eris · '+({place:'Đang chuyển ',grab:'Đang cầm ',point:'Đang chỉ ',
          move:'Đang kéo ',release:'Đang thả '}[action] || '')+describe(id);
      },
      done(cmd,status) {
        if(cmd.local) {
          bridge.reflexDone(status);
          if(status==='done') react('Đã dời '+describe(cmd.target)+' ra mép.');
        }
        else ack=cmd.id;
        if(status==='taken') react('Nhường ông đấy.');
        if (status!=='done') {
          const why={missing:'Vật không còn ở đó',taken:'Nhường bạn',blocked:'Vướng vật khác',empty:'Không có vật',
            changed:'Thí nghiệm đã đổi',cancelled:'Đã dừng'};
          output.textContent='Eris · '+(why[status] || 'Dừng thao tác');
        } else if (cmd.target) {
          const action={place:'Đã đặt ',grab:'Đang giữ ',point:'Chỉ ',move:'Đã kéo ',release:'Đã thả ',cut:'Tháo '};
          output.textContent='Eris · '+(action[cmd.action] || '')+describe(cmd.target);
        } else if (labels[cmd.action]) output.textContent='Eris · '+labels[cmd.action];
        updateHud();
        report(null,cmd.target,status,cmd.local);
      },
      expired() { output.textContent='Eris · Đã thả vật'; report(null,null,'timeout'); },
    });
  }

  function start() {
    engine = Engine.create();
    engine.gravity.scale = 0;
    elapsed = 0;
    trail = [];
    paused = !orbit && !isBridge && !wreck;
    warning=snapped=false;
    if(wreck) {
      wreck=window.createWrecking(engine,ctx);
      return;
    }
    gravity = true;
    crashed = collided = false;
    if (isBridge) {
      bridge = window.createBridge(engine, ctx, art, mode);
      return;
    }
    const opts = { frictionAir: 0, friction: 0, restitution: 1 };
    if (orbit) {
      a = Bodies.circle(0, 0, 30, { isStatic: true, collisionFilter: { mask: 0 } });
      b = Bodies.circle(R, 0, 7, opts);
      a.plugin.attractors = [(center, satellite) => {
        if (!gravity) return;
        const d = Vector.sub(center.position, satellite.position);
        return Vector.mult(d, satellite.mass * MU / Vector.magnitude(d) ** 3);
      }];
      Body.setVelocity(b, { x: 0, y: -circular(R) });
    } else {
      a = Bodies.rectangle(-196, 0, 52, 44, opts);
      b = Bodies.rectangle(0, 0, 52, 44, opts);
      for (const body of [a, b]) {
        Body.setMass(body, 1);
        Body.setInertia(body, Infinity);
      }
      Matter.Events.on(engine, 'collisionStart', () => { collided = true; });
    }
    Composite.add(engine.world, [a, b]);
  }

  function sample() {
    const base = { paused, can_undo: history.length > 0 };
    if(wreck) return {...base,...wreck.sample()};
    if (isBridge) return { ...base, ...bridge.sample() };
    if (!orbit) return { ...base, mass_a: a.mass, mass_b: b.mass, velocity_a: round(a.velocity.x),
      velocity_b: round(b.velocity.x), restitution: a.restitution, collided };
    const r = Vector.magnitude(b.position);
    return { ...base, radius: round(r / R), speed: round(b.speed * 60 / R),
      circular_speed: round(circular(r) * 60 / R), radial_speed: round(Vector.dot(b.velocity, b.position) / r * 60 / R),
      gravity, crashed };
  }

  function report(event,target,result,local) {
    needsReport=false;
    lastReport = performance.now();
    const body = JSON.stringify({ run, ack, sample: sample(), event,target,result,local,view:hands.state() });
    posts = posts.then(() => fetch('/api/lab', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body,
      signal: AbortSignal.timeout(2500),
    })).catch(() => {});
  }

  function save() {
    if (isBridge || wreck) history.push({paused, scene:(wreck || bridge).snapshot()});
    else history.push({ paused, gravity, crashed, collided, bodies: [a, b].map(x => ({
      position: { ...x.position }, velocity: { ...x.velocity }, mass: x.mass, restitution: x.restitution,
    })) });
    if (history.length > 16) history.shift();
  }

  function restore() {
    if (!history.length) return;
    const saved = history.pop();
    start();
    if (isBridge || wreck) { paused = saved.paused; (wreck || bridge).load(saved.scene); return; }
    ({ paused, gravity, crashed, collided } = saved);
    saved.bodies.forEach((s, i) => {
      const body = [a, b][i];
      if (body.isStatic) return;
      Body.setPosition(body, s.position);
      Body.setVelocity(body, s.velocity);
      Body.setMass(body, s.mass);
      body.restitution = s.restitution;
    });
  }

  function act(action, human = true, joint) {
    if(isBridge && (['drop','heavy_drop'].includes(action) && sample().cargo>=12 ||
      action==='repair' && !sample().broken || action==='cut' && sample().mode==='versus')) return false;
    if (human && !['pause','resume','drop','heavy_drop'].includes(action)) {
      if (user.holding) endDrag(true);
      hands.interrupt(action==='cut' ? 'changed' : 'cancelled');
    }
    if (!wreck && !isBridge && !orbit && action === 'resume' && !a.speed && !b.speed) action='launch';
    if(['reset','repair','undo'].includes(action)) reaction.hidden=true;
    if (action === 'undo') restore();
    else if (action === 'pause' || action === 'resume') paused = action === 'pause' || crashed;
    else {
      save();
      if (action === 'reset' || action==='repair') start();
      else if(wreck) {
        if(!sample().parked) { history.pop();return false; }
        wreck.release();
      }
      else if (isBridge) {
        if(!bridge.command(action)) {history.pop();return false;}
        if(action==='drop') bridge.drop();
        if(action==='heavy_drop') bridge.drop(0,3);
        if(Object.hasOwn(bridge.modes,action)) mode=action;
        if (action === 'cut') bridge.cut(joint);
      } else if (orbit) {
        if (action === 'rescue') {
          let r = Vector.magnitude(b.position);
          if (crashed || r > R * 3) {
            Body.setPosition(b, { x: R, y: 0 });
            r = R;
          }
          const tangent = Vector.perp(Vector.normalise(b.position), true);
          Body.setVelocity(b, Vector.mult(tangent, circular(r)));
          gravity = true;
          paused = crashed = false;
          trail = [];
        } else if (action === 'gravity_on' || action === 'gravity_off') {
          gravity = action === 'gravity_on';
        } else {
          const factor = action === 'boost' ? 1.2 : 0.8;
          Body.setVelocity(b, Vector.mult(b.velocity, Math.min(factor, 10 / (b.speed || 1))));
        }
      } else {
        const mass = b.mass, restitution = a.restitution;
        if (collided || (action === 'launch' && (a.speed || b.speed))) start();
        Body.setMass(b, action === 'heavy' ? 3 : action === 'equal' ? 1 : mass);
        a.restitution = b.restitution = action === 'elastic' ? 1 : action === 'inelastic' ? 0 : restitution;
        if (action === 'launch') {
          Body.setVelocity(a, { x: 3, y: 0 }); // 60 world pixels per metre
          paused = false;
        }
      }
    }
    output.textContent = (human ? 'Bạn' : 'Eris') + ' · ' + (joint == null ? (labels[action] || bridge.modes[action]) : 'Tháo khớp ' + (joint+1));
    updateHud();
    if (human) report(action,action==='cut' ? 'joint_'+((joint ?? 7)+1) : null);
  }

  function updateHud() {
    pauseButton.textContent = paused ? '▶' : '⏸';
    const s = sample();
    if(isBridge) {
      picker.value=mode=s.mode;
      const hint=bridge.hint();
      if(subtitle.textContent!==hint) subtitle.textContent=hint;
      if(s.broken && !snapped) {
        creak(true);
        react(s.cause==='overload'?'Quá tải rồi.':'Đứt rồi. Đợi chút…');
      }
      else if(!warning && s.stress_pct>=80) creak(false);
      warning=s.stress_pct>=80;snapped=!!s.broken;
      telemetry.classList.toggle('danger',warning);
    }
    const chips = wreck ? [
      ['Lượt thả',s.hits],['Gạch lệch',s.displaced+' / 24'],['Mục tiêu',s.displaced>=12?'Đạt':'12 viên'],
    ] : isBridge ? [
      ['Thùng', s.cargo + ' / 12'], ['Đã rơi', s.fallen],
      s.broken ? ['Đứt',s.broken] : ['Khớp '+s.weakest,s.stress_pct+'%'],
      s.goal ? ['Giữ '+s.goal+' thùng', (s.cargo>=s.goal && !s.broken ? (s.stable_ms/1000).toFixed(1):'0')+' / 3 s']
        : ['Võng',s.broken?'—':s.sag_percent+'%'],

    ] : orbit ? [
      [crashed ? 'Va chạm' : gravity ? 'Có lực hút' : 'Thả trôi', paused ? 'Dừng' : ''],
      ['r', s.radius.toFixed(2) + ' R'], ['v', s.speed.toFixed(2) + ' R/s'],
      ['v tròn', gravity ? s.circular_speed.toFixed(2) + ' R/s' : '—'],
    ] : [
      [collided ? 'Sau va chạm' : 'Trước va chạm', s.restitution ? 'Đàn hồi' : 'Mềm'],
      ['vₐ', s.velocity_a.toFixed(2) + ' m/s'], ['vᵦ', s.velocity_b.toFixed(2) + ' m/s'],
      ['p', (s.velocity_a + s.mass_b * s.velocity_b).toFixed(2) + ' kg·m/s'],
    ];
    const html = chips.map(([k,v]) => '<div class="metric-chip"><span>' + k + '</span><strong>' + v + '</strong></div>').join('');
    if (telemetry.innerHTML !== html) telemetry.innerHTML = html;
    for (const btn of tools.querySelectorAll('button')) {
      const key = btn.dataset.action;
      if(key==='swing') btn.disabled=!s.parked;
      if(key==='brace') {
        btn.disabled=s.braces.length>=2 || !!s.broken || s.braces.includes(s.weakest);
        btn.textContent='Gia cố · '+(2-s.braces.length);
      }
      if(key==='repair') btn.hidden=!s.broken;
      if(key==='cut') btn.hidden=s.mode==='versus' || !!s.broken;
      if (key === 'drop' || key==='heavy_drop') btn.disabled = s.cargo >= 12;
      if (key === 'cut') btn.disabled = isBridge && bridge.centerBroken();
      if (key === 'undo') btn.disabled = !history.length;
      if (key.startsWith('gravity_')) btn.hidden = (key === 'gravity_on') === gravity;
      if (key === 'heavy' || key === 'equal') btn.hidden = (key === 'heavy') === (b.mass === 3);
      if (key === 'elastic' || key === 'inelastic') btn.hidden = (key === 'elastic') === !!a.restitution;
    }
    lastPaint = performance.now();
  }

  function sync(state) {
    const lab = state.lab;
    tools.hidden = !lab;
    if (run && (run!==lab?.run || !state.visible)) {
      if (user.holding) endDrag(true);
      hands.interrupt();
      reaction.hidden=true;
      clearPointer();
    }
    if (!lab) {
      if (run) telemetry.replaceChildren();
      run = drag = null;
      return;
    }
    if (run !== lab.run) {
      run = lab.run;
      ack = lab.ack;
      drag = null;
      history = [];
      orbit = state.scene === 'orbit';
      isBridge = state.scene === 'bridge';
      wreck=state.scene==='wrecking_ball';
      mode=state.params.mode;
      telemetry.classList.remove('danger');
      start();
      hands=createHands(state.scene);
      paused = state.params.paused ?? paused;
      tools.replaceChildren();
      if(isBridge) {
        picker=document.createElement('select');
        picker.className='mini-pill';
        picker.setAttribute('aria-label','Chế độ chơi');
        for(const [key,name] of Object.entries(bridge.modes)) picker.add(new Option(name,key));
        picker.onchange=()=>act(picker.value);
        tools.append(picker);
      }
      const actions = wreck ? ['swing'] : isBridge ? ['drop','heavy_drop','brace','cut','repair'] : orbit ? ['boost','brake','gravity_off','gravity_on','rescue']
        : ['launch','heavy','equal','elastic','inelastic'];
      for (const action of [...actions, 'undo']) {
        const btn = document.createElement('button');
        btn.className = 'mini-pill' + (['rescue','launch','drop','swing'].includes(action) ? ' accent' : '');
        btn.dataset.action = action;
        btn.textContent = labels[action];
        btn.onclick = () => act(action);
        tools.append(btn);
      }
      output = document.createElement('output');
      output.textContent = wreck ? 'Kéo tạ sang trái rồi thả' : isBridge ? 'Kéo thùng để đổi tải trọng' : orbit ? 'R = bán kính ban đầu' : 'Chọn cấu hình rồi phóng';
      tools.append(output);
      report();
    }
    hands.accept(lab.pending.filter(cmd=>cmd.id>ack));
    updateHud();
  }

  function step() {
    if(wreck) {
      Engine.update(engine,STEP);
      wreck.tick();
      return;
    }
    if (isBridge) {
      Engine.update(engine, STEP);
      if (bridge.tick()) {
        if(bridge.sample().broken && hands.active()) hands.interrupt('changed');
        report();
      }
      return;
    }
    if (orbit) MatterAttractors.Engine.update(engine);
    const before = collided;
    Engine.update(engine, STEP);
    if (orbit) {
      const r = Vector.magnitude(b.position);
      trail.push({ ...b.position });
      if (trail.length > 1200) trail.shift();
      if (r <= 37) crashed = paused = true;
      if (r >= R * 5 && Vector.dot(b.position, b.velocity) > 0) paused = true;
    } else if (Math.max(Math.abs(a.position.x), Math.abs(b.position.x)) >= 260) paused = true;
    if (paused || collided !== before) report();
  }

  function line(p, q, color, width = 1) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
  }

  function drawOrbit() {
    const p = b.position;
    ctx.strokeStyle = '#a5d6ff96';
    ctx.setLineDash([4, 6]);
    ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.stroke();
    line(a.position, p, '#b6d8e384');
    ctx.setLineDash([]);
    ctx.beginPath();
    for (const pt of trail) ctx.lineTo(pt.x, pt.y);
    ctx.strokeStyle = '#38bdf8aa'; ctx.lineWidth = 1.5; ctx.stroke();
    art.earth();
    const v = Vector.mult(b.velocity, 32);
    const tip = Vector.add(p, v);
    line(p, tip, amber, 1.8);
    for (const angle of [-.45, .45]) {
      line(tip, Vector.sub(tip, Vector.rotate(Vector.mult(Vector.normalise(v), 7), angle)), amber, 2);
    }
    art.satellite(p,b.velocity,crashed);
  }

  function frame(dt, w, h) {
    if(isBridge && !paused && !hands.active()) hands.reflex(bridge.plan());
    hands.step(dt);
    elapsed += dt * 1000;
    while (elapsed >= STEP) {
      if (!paused && (isBridge || (!user.holding && !hands.eris.holding))) step();
      elapsed -= STEP;
    }
    origin = { x: w / 2, y: h / 2 + 15 };
    if (isBridge || wreck) {
      origin.y=h*.5;
      scale=Math.min(w/900,h/440);
    } else if (orbit) {
      const extent = Math.max(180, Vector.magnitude(b.position) + 42);
      if (!user.holding) scale=Math.max(.1, Math.min(w-30,h-80)/(2*extent));
    } else {
      scale=Math.min(w/640,h/210);
      origin.y=h*.55;
    }
    art.world(orbit ? 'orbit' : isBridge ? 'valley' : 'rail',w,h);
    ctx.save();
    ctx.translate(origin.x, origin.y);
    ctx.scale(scale, scale);
    if(wreck) wreck.draw(w/(2*scale));
    else if (isBridge) bridge.draw(w/(2*scale));
    else if (orbit) drawOrbit();
    else {
      art.rail(w/(2*scale));
      art.train(a.position.x,a.velocity.x,'A',a.mass,1);
      art.train(b.position.x,b.velocity.x,'B',b.mass,-1);
    }
    ctx.restore();
    const now = performance.now();
    if (hoverPosition && !user.holding) {
      user.xy=pointer({clientX:hoverPosition.x,clientY:hoverPosition.y});
      const hover=at(user.xy);
      if (user.hover!==hover) { user.hover=hover; needsReport=true; }
    }
    hands.paint(origin,scale,w,h);
    if (now - lastPaint >= 100) updateHud();
    if (user.holding && holdSince && now-holdSince>800) {
      holdSince=0;
      report('holding',user.holding);
    }
    const busy=needsReport || user.holding || hands.active();
    if (now-lastReport>(busy ? 130 : 650)) report();
  }

  function pointer(e) {
    const rect = canvas.getBoundingClientRect();
    return { x: (e.clientX - rect.left - origin.x) / scale, y: (e.clientY - rect.top - origin.y) / scale };
  }
  function track(e) {
    hoverPosition={x:e.clientX,y:e.clientY};
    user.xy=pointer(e);
    user.hover=user.holding || at(user.xy);
    needsReport=true;
  }
  function clearPointer() {
    hoverPosition=user.xy=user.hover=null;
    needsReport=true;
  }
  function endDrag(cancelled) {
    const id=user.holding;
    if (!id) return;
    const pointerId=drag;
    drag=user.holding=null;
    holdSince=0;
    release(id);
    if (canvas.hasPointerCapture(pointerId)) canvas.releasePointerCapture(pointerId);
    if (cancelled) clearPointer();
    else output.textContent=wreck?'Bạn · Thả tạ':isBridge ? 'Bạn · Di chuyển thùng' : orbit ? 'Bạn · Kéo vệ tinh' : 'Bạn · Di chuyển xe';
    report(cancelled ? null : 'drag',id);
  }
  canvas.addEventListener('pointerdown', e => {
    if (!run || !origin || drag !== null || !e.isPrimary || e.button!==0) return;
    track(e);
    const id=user.hover;
    if (!id || id==='planet') return;
    if (id.startsWith('joint_')) return act('cut',true,Number(id.slice(6))-1);
    const takeover=hands.targeting(id);
    if (takeover) hands.interrupt('taken');
    save();
    hold(id);
    user.holding=id;
    drag=e.pointerId;
    holdSince=takeover ? 0 : performance.now();
    if (takeover) output.textContent='Eris · Nhường bạn';
    canvas.setPointerCapture(drag);
    report(takeover ? 'takeover' : null,id);
  });
  canvas.addEventListener('pointermove', e => {
    if (!run || !origin || !e.isPrimary) return;
    track(e);
    if (drag===e.pointerId) move(user.holding,user.xy);
  });
  canvas.addEventListener('pointerleave', () => { if (drag===null) clearPointer(); });
  canvas.addEventListener('pointerup', e => { if (drag===e.pointerId) endDrag(false); });
  for (const event of ['pointercancel','lostpointercapture']) {
    canvas.addEventListener(event, e=>{ if (drag===e.pointerId) endDrag(true); });
  }
  window.addEventListener('blur',()=>{ if (run) { endDrag(true); clearPointer(); } });
  return { sync, frame, reset: () => act('reset'), togglePause: () => act(paused ? 'resume' : 'pause') };
};
