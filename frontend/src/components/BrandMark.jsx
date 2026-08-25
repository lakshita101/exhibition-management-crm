import { useEffect, useState } from 'react';
import { BarChart3 } from 'lucide-react';
import { getCachedBranding, loadBranding } from '../brandingService';

export default function BrandMark({size=25}){
  const [brand,setBrand]=useState(getCachedBranding()||{company_name:'Globesctive CRM'});
  useEffect(()=>{loadBranding().then(setBrand);const update=e=>setBrand(e.detail);window.addEventListener('crm:branding-updated',update);return()=>window.removeEventListener('crm:branding-updated',update);},[]);
  const url=brand.logo_url?`http://localhost:8000${brand.logo_url}`:null;
  return <>{url?<img className="crm-company-logo" src={url} alt=""/>:<BarChart3 size={size}/>}<span>{brand.company_name||'Globesctive CRM'}</span></>;
}
