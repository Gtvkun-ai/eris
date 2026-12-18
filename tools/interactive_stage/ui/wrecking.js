'use strict';

// Adapted from Matter.js examples/wreckingBall.js (MIT, vendor/matter.LICENSE.txt).
window.createWrecking = function(engine,ctx) {
  const {Bodies,Body,Composite,Composites,Constraint,Query}=Matter;
  engine.gravity.scale=.0008;
  const pin={x:-60,y:-100}, length=180;
  const stack=Composites.stack(27,-69,4,6,0,0,(x,y)=>Bodies.rectangle(x,y,34,34,{friction:.64}));
  const ball=Bodies.circle(-240,-100,37,{density:.036,frictionAir:.003});
  const tether=Constraint.create({pointA:pin,bodyB:ball,length,stiffness:1});
  const bodies=[ball,...stack.bodies];
  const home=stack.bodies.map(b=>({...b.position}));
  Composite.add(engine.world,[stack,ball,tether,Bodies.rectangle(0,160,1100,50,{isStatic:true}),
    ...[-1,1].map(side=>Bodies.rectangle(side*427,0,36,450,{isStatic:true}))]);
  let steady=0, hits=0, flight=0, lastScore=0;
  function hold() {
    Body.setStatic(ball,true);
    steady=0;
  }
  function release() {
    if(ball.isStatic) {Body.setStatic(ball,false); hits++;steady=flight=0;}
  }
  function move(_,p) {
    const angle=Math.atan2(p.x-pin.x,Math.max(0,p.y-pin.y));
    const pos={x:pin.x+length*Math.sin(angle),y:pin.y+length*Math.cos(angle)};
    Body.setPosition(ball,pos);
    return pos;
  }
  function score() {
    return stack.bodies.filter((b,i)=>Matter.Vector.magnitude(Matter.Vector.sub(b.position,home[i]))>32).length;
  }
  function sample() {
    return {hits,displaced:score(),parked:ball.isStatic,settled:steady>=150};
  }
  function tick() {
    // Wait for the first swing, then 1.25 seconds of unchanged score.
    // The pendulum can keep swinging through empty space.
    if(!ball.isStatic) flight++;
    const current=score();
    steady=(!ball.isStatic && flight<150) || current!==lastScore ? 0 : steady+1;
    lastScore=current;
  }
  function snapshot() {
    return {hits,steady,flight,lastScore,parked:ball.isStatic,bodies:bodies.map(b=>[{...b.position},{...b.velocity},b.angle,b.angularVelocity])};
  }
  function load(s) {
    Body.setStatic(ball,s.parked);
    hits=s.hits;steady=s.steady;flight=s.flight;lastScore=s.lastScore;
    bodies.forEach((b,i)=>{
      const [p,v,a,w]=s.bodies[i];
      Body.setPosition(b,p);Body.setAngle(b,a);Body.setVelocity(b,v);Body.setAngularVelocity(b,w);
    });
  }
  function draw(width) {
    ctx.fillStyle='#272a33';ctx.fillRect(-width,135,width*2,500);
    ctx.fillStyle='#c89664';ctx.fillRect(-width,135,width*2,5);
    const circle=(x,y,r,c)=>{ctx.fillStyle=c;ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);ctx.fill();};
    stack.bodies.forEach((b,i)=>{
      ctx.save();ctx.translate(b.position.x,b.position.y);ctx.rotate(b.angle);
      ctx.fillStyle='#452e2d';ctx.fillRect(-17,-17,34,34);
      ctx.fillStyle=['#b05a38','#c27948','#ad6446'][i%3];ctx.fillRect(-16,-16,32,29);
      ctx.fillStyle='#edab69';ctx.fillRect(-16,-16,32,4);
      ctx.fillStyle='#894936';ctx.fillRect(-10,-7,20,14);
      ctx.restore();
    });
    const {x,y}=ball.position;
    ctx.strokeStyle='#272735';ctx.lineWidth=6;
    ctx.beginPath();ctx.moveTo(-375,-100);ctx.lineTo(pin.x,pin.y);ctx.lineTo(x,y);ctx.stroke();
    circle(pin.x,pin.y,10,'#342831');circle(pin.x,pin.y,5,'#ffcd76');
    circle(x,y,38,'#202336');circle(x,y-3,34,'#515565');circle(x,y,29,'#383b4d');
    circle(x-13,y-16,7,'#7e8292');
    for(let i=-1;i<=1;i++)circle(x+14*i,y+6,3,'#dfa566');
  }
  hold();
  return {hold,release,move,draw,tick,sample,snapshot,load,objects:()=>({ball}),
    at:p=>Query.point([ball],p).length?'ball':null};
};
