import React,{useRef,useEffect,useState} from 'react';import {createRoot} from 'react-dom/client';import {AnimatedBeam} from '@/components/ui/animated-beam';import {AnimatedThemeToggler} from '@/components/ui/animated-theme-toggler';import {Bot,Mail} from 'lucide-react';import {animate,useReducedMotion} from 'motion/react';import './style.css';
type Agent={name:string;active:boolean;busy:boolean};
function Network({agents}:{agents:Agent[]}){
 const container=useRef<HTMLDivElement>(null),core=useRef<HTMLDivElement>(null);
 const refs=React.useMemo(()=>agents.map(()=>React.createRef<HTMLDivElement>()),[agents]);
 const reduced=useReducedMotion();
 return <div ref={container} className="relative flex w-full items-center justify-center overflow-hidden p-10" style={{minHeight:300}}>
 <div className="flex w-full max-w-lg items-center justify-between gap-10">
 {[0,1,2].map(col=><div key={col} className="flex flex-col items-center justify-center gap-10">{col===1?<div ref={core} className="beam-node beam-core"><Mail size={32}/><span className="beam-label absolute top-full mt-2">Tayori</span></div>:agents.map((a,i)=>i%2===(col===0?0:1)?<div key={a.name} className="relative"><div ref={refs[i]} className="beam-node"><Bot size={23}/></div><span className="beam-label absolute top-full left-1/2 -translate-x-1/2 mt-1 whitespace-nowrap">{a.name}</span></div>:null)}</div>)}
 </div>
 {agents.map((a,i)=><AnimatedBeam key={a.name} containerRef={container} fromRef={refs[i]} toRef={core} curvature={0} reverse={i%2===1} pathColor="#91bce9" pathWidth={2} pathOpacity={a.active?1:.6} gradientStartColor="#91bce9" gradientStopColor="#d0f4ff" duration={4} className={a.busy&&!reduced?"tayori-link":"tayori-link idle-link"}/>)}
 </div>
}
function Theme(){useEffect(()=>{const root=document.documentElement;const sync=()=>{root.dataset.theme=root.classList.contains('dark')?'dark':'light';try{localStorage.setItem('tayori-theme',root.dataset.theme)}catch{}};const observer=new MutationObserver(sync);observer.observe(root,{attributes:true,attributeFilter:['class']});return()=>observer.disconnect()},[]);return <AnimatedThemeToggler className="theme-button" aria-label="Toggle appearance"/>}
const root=document.documentElement;root.classList.toggle('dark',root.dataset.theme==='dark');document.querySelectorAll<HTMLElement>('[data-network]').forEach(el=>createRoot(el).render(<Network agents={JSON.parse(el.dataset.network||'[]')}/>));document.querySelectorAll<HTMLElement>('.theme-slot').forEach(el=>createRoot(el).render(<Theme/>));window.addEventListener('tayori:enter',((ev:CustomEvent)=>{animate(ev.detail,{opacity:[0,1],y:[4,0]},{duration:matchMedia('(prefers-reduced-motion: reduce)').matches?0:.2})}) as EventListener);