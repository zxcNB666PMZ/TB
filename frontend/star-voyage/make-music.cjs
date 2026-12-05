const fs=require('fs');
const path=require('path');
// An original, gentle C-major tune: marimba melody, soft plucked chords and bass.
const rate=22050,beat=60/104,bars=16,seconds=bars*4*beat;
const samples=new Float32Array(Math.ceil((seconds+2)*rate));
const frequency=n=>440*Math.pow(2,(n-69)/12);
function note(midi,start,length,level,timbre='bell'){
 const f=frequency(midi),end=Math.min(samples.length,Math.ceil((start+length)*rate));
 for(let i=Math.floor(start*rate);i<end;i++){
  const t=i/rate-start,attack=Math.min(1,t/.012),release=Math.min(1,(length-t)/.08);
  const env=attack*release*Math.exp(-t*(timbre==='bass'?3:5));
  const wave=Math.sin(2*Math.PI*f*t)+(timbre==='bell'?.23*Math.sin(2*Math.PI*f*2*t)*Math.exp(-t*8):.12*Math.sin(2*Math.PI*f*2*t));
  samples[i]+=wave*env*level;
 }
}
const chords=[[60,64,67],[55,59,62],[57,60,64],[53,57,60]];
const melody=[
 [76,79,81,79,76,74,72,null],[74,76,79,76,74,71,67,null],
 [72,76,81,79,76,74,72,null],[69,72,77,76,74,72,69,null],
 [76,79,84,83,81,79,76,null],[74,79,83,81,79,76,74,null],
 [72,76,81,79,76,74,72,74],[77,76,74,72,71,74,72,null]
];
for(let b=0;b<bars;b++){
 const start=b*4*beat,c=chords[b%4];
 note(c[0]-12,start,beat*1.8,.15,'bass');note(c[0]-12,start+2*beat,beat*1.8,.12,'bass');
 for(let k=0;k<8;k++)note(c[k%3]+12,start+k*.5*beat,beat*.9,.055);
 melody[b%8].forEach((n,k)=>{if(n!==null)note(n,start+k*.5*beat,beat*.85,.12)});
}
// End on a soft tonic, then leave a short natural decay before looping.
for(const n of [60,64,67,72])note(n,seconds,1.8,.07);
const bytes=Buffer.alloc(44+samples.length*2);
bytes.write('RIFF');bytes.writeUInt32LE(bytes.length-8,4);bytes.write('WAVEfmt ',8);bytes.writeUInt32LE(16,16);bytes.writeUInt16LE(1,20);bytes.writeUInt16LE(1,22);bytes.writeUInt32LE(rate,24);bytes.writeUInt32LE(rate*2,28);bytes.writeUInt16LE(2,32);bytes.writeUInt16LE(16,34);bytes.write('data',36);bytes.writeUInt32LE(samples.length*2,40);
for(let i=0;i<samples.length;i++){const fade=Math.min(1,i/(rate*.08),(samples.length-i)/(rate*.4));bytes.writeInt16LE(Math.round(Math.tanh(samples[i])*fade*30000),44+i*2)}
fs.writeFileSync(path.join(__dirname,'cloud-letter.wav'),bytes);
console.log(`Created cloud-letter.wav (${(samples.length/rate).toFixed(1)} seconds)`);
