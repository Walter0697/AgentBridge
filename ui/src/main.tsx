import React,{useRef,useEffect,useState} from 'react';import {createRoot} from 'react-dom/client';import {AnimatedBeam} from '@/components/ui/animated-beam';import {AnimatedThemeToggler} from '@/components/ui/animated-theme-toggler';import {Bot,Mail} from 'lucide-react';import {animate,useReducedMotion} from 'motion/react';import './style.css';
type Agent={name:string;active:boolean;busy:boolean};
function Network({agents}:{agents:Agent[]}){
 const container=useRef<HTMLDivElement>(null),core=useRef<HTMLDivElement>(null);
 const refs=React.useMemo(()=>agents.map(()=>React.createRef<HTMLDivElement>()),[agents]);
 const reduced=useReducedMotion();const [ready,setReady]=useState(false);
 useEffect(()=>{const frame=requestAnimationFrame(()=>setReady(true));return()=>cancelAnimationFrame(frame)},[]);
 const height=Math.max(260,Math.ceil(agents.length/2)*92+48);
 const positions=agents.map((a,i)=>{const count=Math.ceil((agents.length-i%2)/2);return {x:i%2===0?20:80,y:50+(Math.floor(i/2)-(count-1)/2)*92/height*100}});
 return <div ref={container} className="beam-layout" style={{display:'block',position:'relative',height,padding:0,isolation:'isolate'}}>
 <svg aria-hidden="true" viewBox="0 0 1000 1000" preserveAspectRatio="none" style={{position:'absolute',inset:0,width:'100%',height:'100%',zIndex:1,pointerEvents:'none',display:'block'}}>
 {agents.map((a,i)=>{const p=positions[i],x=p.x*10,y=p.y*10,m=(x+500)/2;return <path key={a.name} d={`M ${x} ${y} C ${m} ${y}, ${m} 500, 500 500`} style={{fill:'none',stroke:a.busy?'#91bce9':'#789cbe',strokeWidth:a.busy?2.5:2,strokeDasharray:a.busy?'none':'3 6',strokeLinecap:'round',opacity:a.active?1:.65,vectorEffect:'non-scaling-stroke'}}/>})}
 </svg>
 {agents.map((a,i)=><div key={a.name} style={{position:'absolute',left:positions[i].x+'%',top:positions[i].y+'%',transform:'translate(-50%,-50%)',zIndex:3}}><div ref={refs[i]} className="beam-node" title={a.active?'Authorized':'Inactive credential'}><Bot size={23}/></div><span className="beam-label" style={{position:'absolute',top:'calc(100% + 6px)',left:'50%',transform:'translateX(-50%)',whiteSpace:'nowrap'}}>{a.name}</span></div>)}
 <div style={{position:'absolute',left:'50%',top:'50%',transform:'translate(-50%,-50%)',zIndex:3}}><div ref={core} className="beam-node beam-core"><Mail size={32}/></div><span className="beam-label" style={{position:'absolute',top:'calc(100% + 6px)',left:'50%',transform:'translateX(-50%)'}}>Tayori</span></div>
 {ready&&agents.map((a,i)=>a.busy&&a.active&&!reduced?<AnimatedBeam key={a.name} containerRef={container} fromRef={refs[i]} toRef={core} curvature={0} reverse={i%2===1} duration={3.5} delay={i*.35} pathOpacity={0} gradientStartColor="#91bce9" gradientStopColor="#d0f4ff" className="tayori-beam"/>:null)}
 </div>
}
function Theme(){useEffect(()=>{const root=document.documentElement;const sync=()=>{root.dataset.theme=root.classList.contains('dark')?'dark':'light';try{localStorage.setItem('tayori-theme',root.dataset.theme)}catch{}};const observer=new MutationObserver(sync);observer.observe(root,{attributes:true,attributeFilter:['class']});return()=>observer.disconnect()},[]);return <AnimatedThemeToggler className="theme-button" aria-label="Toggle appearance"/>}
const root=document.documentElement;root.classList.toggle('dark',root.dataset.theme==='dark');document.querySelectorAll<HTMLElement>('[data-network]').forEach(el=>createRoot(el).render(<Network agents={JSON.parse(el.dataset.network||'[]')}/>));document.querySelectorAll<HTMLElement>('.theme-slot').forEach(el=>createRoot(el).render(<Theme/>));window.addEventListener('tayori:enter',((ev:CustomEvent)=>{animate(ev.detail,{opacity:[0,1],y:[4,0]},{duration:matchMedia('(prefers-reduced-motion: reduce)').matches?0:.2})}) as EventListener);