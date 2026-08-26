const API='http://localhost:8000';
let cached=null;

export function applyBrandColor(value){
  const color=/^#[0-9a-f]{6}$/i.test(value||'')?value:'#2563eb';
  const [r,g,b]=[color.slice(1,3),color.slice(3,5),color.slice(5,7)].map(x=>parseInt(x,16));
  const luminance=(.2126*r+.7152*g+.0722*b)/255;
  document.documentElement.style.setProperty('--crm-primary',color);
  document.documentElement.style.setProperty('--crm-primary-text',luminance>.62?'#172033':'#ffffff');
  document.documentElement.style.setProperty('--crm-primary-readable',luminance>.62?'#1d4ed8':color);
}

export async function loadBranding(force=false){
  if(cached&&!force)return cached;
  const previous=cached;
  try{const response=await fetch(`${API}/api/public/branding`);cached=(await response.json()).data;}catch{cached={company_name:'Globesctive CRM',primary_color:'#2563eb',logo_url:null,enabled_modules:[]};}
  applyBrandColor(cached?.primary_color);
  document.documentElement.dataset.crmCurrency=cached?.currency||'INR';
  document.documentElement.dataset.crmTimezone=cached?.timezone||'Asia/Kolkata';
  if(!previous||JSON.stringify(previous)!==JSON.stringify(cached)){
    window.dispatchEvent(new CustomEvent('crm:branding-updated',{detail:cached}));
    window.dispatchEvent(new CustomEvent('crm:settings-updated',{detail:cached}));
  }
  return cached;
}

export function getCachedBranding(){return cached;}
export function clearBrandingCache(){cached=null;return loadBranding();}
export function startRuntimeSettingsSync(interval=3000){
  loadBranding(true);
  const timer=window.setInterval(()=>loadBranding(true),interval);
  return()=>window.clearInterval(timer);
}
