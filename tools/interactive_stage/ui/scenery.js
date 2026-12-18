'use strict';

// Cache the painted backdrops at display resolution. Dynamic objects stay in simulation space.
window.createLabArt = function createLabArt(ctx) {
  let layer, key, seed, planet;
  const rand = () => (seed = Math.imul(1664525, seed) + 1013904223 >>> 0) / 4294967296;
  const tau = Math.PI * 2;
  const canvas = (w, h) => Object.assign(document.createElement('canvas'), { width:w, height:h });
  function wash(g, y, height, colors, w) {
    const gradient = g.createLinearGradient(0, y, 0, y + height);
    colors.forEach((color, i) => gradient.addColorStop(i / (colors.length - 1), color));
    g.fillStyle = gradient;
    g.fillRect(0, y, w, height);
  }
  function circle(g, x, y, r, fill) {
    g.fillStyle = fill;
    g.beginPath(); g.arc(x,y,r,0,tau); g.fill();
  }
  function glow(g,x,y,r,color) {
    const light = g.createRadialGradient(x,y,0,x,y,r);
    light.addColorStop(0,color); light.addColorStop(1,'transparent');
    circle(g,x,y,r,light);
  }
  function polygon(g, color, ...points) {
    g.fillStyle = color; g.beginPath();
    for (let i=0;i<points.length;i+=2) g.lineTo(points[i],points[i+1]);
    g.closePath(); g.fill();
  }
  function pine(g,x,y,h,color) {
    g.fillStyle = color;
    g.fillRect(x-h*.014,y-h,h*.028,h);
    for (let i=1;i<=6;i++) {
      const v=y-h+i*.145*h, a=h*(i*.023+.036);
      polygon(g,color,x-a,v,x-a*.4,v-h*.13,x,v-h*.26,x+a*.58,v-h*.08,x+a,v+h*.012,x,v-h*.045);
    }
  }
  // Fractal ridgelines and broken light on a glacial lake.
  function valley(g,w,h,day) {
    const lake = day ? h*.76 : h*.5 + 155*Math.min(w/900,h/440);
    wash(g,0,h,day ? ['#346589','#8cbed0','#ffe6be','#fbedc7','#587d80'] : ['#345775','#cb8581','#ffbb7a','#ffe0a2','#51757a'],w);
    const sx = (day ? .79 : .698)*w, sy = h*.279;
    glow(g,sx,sy,h*.46,'#ffbe6890');
    circle(g,sx,sy,h*.091,'#fff3bb');
    for(let i=0;i<25;i++) {
      const x=rand()*w, y=rand()*h*.37;
      g.fillStyle = '#ffddae46';
      for (let j=0;j<8;j++) g.fillRect(x+rand()*w*.08,y+rand()*h*.016,rand()*w*.14,rand()*2);
    }
    const colors=day ? ['#9dbcc6','#688998','#587687','#475e71','#264f57','#122f34'] : ['#c3877b','#9f6970','#72586a','#4c4b60','#263d49','#192e38'];
    for(let n=0;n<6;n++) {
      const profile = [];
      for(let x=0;x<=w;x+=2) {
        const u=x/w, k=n*11+(day?1.52:0);
        const ridge = Math.sin(13*u+k)*.067+Math.sin(29*u+3*k)*.029+Math.sin(67*u+k)*.016
          + Math.sin(155*u+4*k)*.006+rand()*.008;
        profile.push((.42+n*.079+ridge-Math.abs(u-.55)*(.34+n*.044))*h);
      }
      const color=colors[n];
      g.beginPath();g.moveTo(0,lake);
      profile.forEach((y,i)=>g.lineTo(2*i,y));
      g.lineTo(w,lake);g.fillStyle=color;g.fill();
      for(let i=0;i<profile.length;i++){
        const y=profile[i],x=i*2;
        if (n<3 && y<h*.42 && profile[i+1]>y) {
          const f=1.8+rand()*1.5;
          polygon(g,day?'#fffdee96':'#ffda9e40',x,y,x+f,y+2,x-h*.076*rand(),y+h*.083);
        }
        if(n>2 && y<lake) pine(g,x,y+4,h*(.014+rand()*.008*(n-1)),color);
      }
      wash(g,h*(.34+.06*n),h*.32,['#ffdfba00','#ffc58939'],w);
    }
    // Reflected silhouette, broken into ripples.
    const water = g.getImageData(0,0,g.canvas.width,g.canvas.height);
    const horizon=Math.floor(lake*g.canvas.height/h), row=g.canvas.width;
    for(let y=horizon;y<g.canvas.height;y++) {
      const source=(horizon-1-Math.floor((y-horizon)*1.6+rand()*6))*row;
      if (source<0) break;
      const dx=Math.floor((rand()-.5)*(1+(y-horizon)*.13));
      for(let x=0;x<row;x++) {
        const src=4*(source+Math.max(0,Math.min(row-1,x+dx))),dst=4*(y*row+x);
        for(let c=0;c<3;c++) water.data[dst+c]=water.data[src+c]*.65+[15,29,32][c];
      }
    }
    g.putImageData(water,0,0);
    for(let i=0;i<550;i++){
      const x=rand()*w,y=lake+rand()*(h-lake);
      g.fillStyle=Math.abs(x-sx)<rand()*w*.11?'#ffc5868a':'#a3d9cc35';
      g.fillRect(x,y,rand()*w*.04,rand()*1.4);
    }
    for(let i=0;i<19;i++){
      const x=(.34+rand()*.17)*w,y=(.22+rand()*.14)*h,r=rand()*4+1;
      polygon(g,'#483b48',x-r,y-r*.3,x,y,x+r,y-r*.6,x,y+r*.45);
    }
  }
  function stars(g,w,h) {
    wash(g,0,h,['#050e1a','#102336','#0b1522'],w);
    g.globalCompositeOperation='lighter';
    for(let i=0;i<220;i++){
      const x=rand()*w, y=(.92-.75*x/w+(rand()-.5)*.51)*h;
      glow(g,x,y,h*(rand()*.29+.08),i%3?'#347eab0c':'#d0978d0d');
    }
    for(let i=0;i<w*h/155;i++){
      const x=rand()*w,y=rand()*h, r=.22+Math.pow(rand(),9)*.95;
      if(r>1.05) glow(g,x,y,r*5,'#90b2ff51');
      g.globalAlpha=.18+rand()*.72;
      circle(g,x,y,r,rand()>.3?'#cae9ff':'#ffdaae');
    }
    g.globalAlpha=1;g.globalCompositeOperation='source-over';
  }
  function world(name,w,h) {
    const dpr=Math.min(devicePixelRatio||1,2);
    const k=[name,w,h,dpr].join();
    if(key!==k){
      seed=3791;
      layer=canvas(w*dpr,h*dpr);
      const g=layer.getContext('2d');
      g.scale(dpr,dpr);
      if(name==='orbit') stars(g,w,h); else valley(g,w,h,name==='rail');
      wash(g,0,h*.33,['#0d1a29ad','#0d1a2900'],w);
      wash(g,h*.8,h*.2,['#09131d00','#09131d88'],w);
      key=k;
    }
    ctx.drawImage(layer,0,0,w,h);
  }
  // Orthographic lit sphere with continents, layered clouds and atmospheric scattering.
  function globe() {
    const img=canvas(320,320),g=img.getContext('2d'),pixels=g.createImageData(320,320);
    const grid=Float32Array.from({length:65536},rand);
    const val=(x,y)=>grid[(x&255)+((y&255)<<8)];
    function noise(x,y) {
      const a=Math.floor(x),b=Math.floor(y),u=x-a,v=y-b;
      return (1-v)*((1-u)*val(a,b)+u*val(a+1,b))+v*((1-u)*val(a,b+1)+u*val(a+1,b+1));
    }
    function terrain(x,y) {
      let sum=0,amp=.52;
      for(let i=0;i<7;i++) { sum+=noise(x,y)*amp; x*=2.17; y*=2.17; amp*=.53; }
      return sum;
    }
    for(let j=0;j<320;j++) for(let i=0;i<320;i++){
      const x=(i-160)/160,y=(j-160)/160,r=x*x+y*y;
      if (r>1) continue;
      const z=Math.sqrt(1-r),u=Math.atan2(x,z)+15,v=Math.asin(y)+8;
      const t=terrain(3*u,3*v),light=Math.max(.025,Math.min(1,(-.68*x-.55*y+.29*z)*1.55));
      const cloud=Math.min(1,Math.max(0,(terrain(4*u+Math.sin(12*v)*.23,9*v+x*1.2)-.5)*5));
      const rgb=t>.585?[70+90*t,130+57*t,106]:[13,54+85*t,118+112*t];
      const rim=(1-z)**3, p=(j*320+i)*4;
      for(let c=0;c<3;c++) pixels.data[p+c]=((1-cloud)*rgb[c]+cloud*243)*light+[4,12,25][c]+rim*[90,171,231][c];
      pixels.data[p+3]=255;
    }
    g.putImageData(pixels,0,0);
    return img;
  }
  function earth() {
    if(!planet) planet=globe();
    ctx.save();
    ctx.shadowColor='#54bbff';ctx.shadowBlur=24;
    ctx.drawImage(planet,-30,-30,60,60);
    ctx.restore();
  }
  function satellite(p,v,crashed) {
    ctx.save();ctx.translate(p.x,p.y);ctx.rotate(Math.atan2(v.y,v.x));
    ctx.fillStyle='#abc7d6';ctx.fillRect(-1,-19,2,38);
    for(const y of [-19,7]){
      ctx.fillStyle='#efc679';ctx.fillRect(-5,y,10,12);
      ctx.fillStyle='#336699';
      for(let i=0;i<3;i++)for(let j=0;j<4;j++)ctx.fillRect(-4.5+i*3,y+.5+j*2.8,2.7,2.5);
    }
    ctx.fillStyle=crashed?'#f25032':'#d07e37';ctx.fillRect(-7,-5,12,10);
    ctx.fillStyle='#ffe395';ctx.fillRect(-7,-5,12,4);
    ctx.fillStyle='#edf1f0';ctx.fillRect(-5,-6,2,12);
    ctx.beginPath();ctx.arc(7,0,6,Math.PI*.5,Math.PI*1.5);ctx.fill();
    circle(ctx,9,0,1,'#fff');ctx.restore();
  }
  function train(x, velocity, name, mass, side){
    const dark='#18242b', paint=side===1?'#ce482a':'#216b68';
    ctx.save();ctx.translate(x,0);ctx.scale(side,1);
    const box=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h);};
    box(-26,11,52,4,dark);
    for (const d of [-17,16]){
      circle(ctx,d,17,6.7,dark);circle(ctx,d,17,4.2,'#7d8580');circle(ctx,d,17,2,dark);
    }
    box(-24,10,48,3,'#0d1720'); box(-22,-10,45,20,paint);
    box(-20,-24,24,15,paint);box(-23,-26,30,3,dark);
    box(-18,-22,9,11,dark);box(-7,-22,9,11,dark);
    box(-17,-21,7,8,'#91b0b0');box(-6,-21,7,8,'#6a8b8d');
    box(-22,-10,45,2,'#f4b968');box(-22,4,45,3,'#f8d6a3');
    box(11,-17,4,7,dark);box(10,-18,6,2,dark);
    for(let i=0;i<5;i++)box(7+i*2.6,-6,1.4,8,'#172b31aa');
    box(22,-6,2,5,'#fff9ab');glow(ctx,24,-4,9,'#ffb269c4');
    ctx.scale(side,1);
    ctx.font='bold 9px Segoe UI';ctx.textAlign='center';ctx.fillStyle='#fff5de';ctx.fillText(name,-9*side,2);
    if (document.body.classList.contains('cinema')) { ctx.restore(); return; }
    ctx.fillStyle='#16252aeb';ctx.beginPath();ctx.roundRect(-25,-51,50,20,3);ctx.fill();
    ctx.fillStyle='#fff4d9';ctx.font='bold 8px Segoe UI';ctx.fillText(name+' · '+mass+' kg',0,-43);
    ctx.font='7px Consolas';ctx.fillText(velocity.toFixed(2)+' m/s',0,-35);
    ctx.restore();
  }
  function rail(width) {
    const box=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h);};
    box(-width,24,width*2,5,'#a79677');box(-width,29,width*2,10,'#21232a');
    box(-width,39,width*2,3,'#101c26');
    for(let x=-Math.ceil(width/80)*80;x<=width;x+=80){
      box(x-6,40,12,200,'#14232c');box(x-11,39,22,7,'#31333a');
      polygon(ctx,'#14232c',x,40,x+49,40,x,82);
      polygon(ctx,'#14232c',x,40,x-49,40,x,82);
      for(let i=0;i<8;i++) box(x+i*10,26,6,6,'#493638');
      for(let i=0;i<4;i++)circle(ctx,x+10+i*20,35,.95,'#a69d87');
    }
    for (const x of [-286,286]){
      box(x,-37,2,61,'#21242a');box(x-4,-46,10,20,'#18232a');
      circle(ctx,x+1,-41,2.9,'#ed512d');circle(ctx,x+1,-32,2.9,'#434545');
      glow(ctx,x,-40,9,'#ff583945');
    }
  }
  return {world, earth, satellite, train, rail, pine, polygon};
};
