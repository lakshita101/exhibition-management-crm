import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { X } from 'lucide-react';
import './SecureFilePreview.css';

async function responseError(error) {
  const payload = error?.response?.data;
  if (payload instanceof Blob) {
    try {
      const parsed = JSON.parse(await payload.text());
      return parsed.detail || parsed.message || 'Preview could not be loaded.';
    } catch { return 'Preview could not be loaded.'; }
  }
  return payload?.detail || payload?.message || error?.message || 'Preview could not be loaded.';
}

export default function SecureFilePreview({ file, onClose }) {
  const [preview,setPreview]=useState({url:'',type:'',error:''});
  const localUrl=useMemo(()=>file.localFile?URL.createObjectURL(file.localFile):'',[file.localFile]);
  useEffect(()=>()=>{if(localUrl)URL.revokeObjectURL(localUrl);},[localUrl]);
  useEffect(()=>{let active=true,url='';
    if(file.localFile)return undefined;
    queueMicrotask(()=>{if(active)setPreview({url:'',type:'',error:''});});
    axios.get(file.url,{headers:{Authorization:`Bearer ${localStorage.getItem('token')||sessionStorage.getItem('token')}`},responseType:'blob'}).then(({data})=>{
      const extension=(file.name||'').split('.').pop()?.toLowerCase();
      const inferred=extension==='pdf'?'application/pdf':['jpg','jpeg'].includes(extension)?'image/jpeg':extension==='png'?'image/png':'';
      const declared=[file.content_type,data.type].find(type=>type&&type!=='application/octet-stream');
      url=URL.createObjectURL(data);if(active)setPreview({url,type:declared||inferred,error:''});
    }).catch(async error=>{const detail=await responseError(error);if(active)setPreview({url:'',type:'',error:detail});});return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[file]);
  const resolved=file.localFile?{url:localUrl,type:file.localFile.type||file.content_type,error:''}:preview;
  return <div className="secure-preview" role="dialog" aria-modal="true"><article><header><div><h3>{file.name}</h3><p>{file.category||'Document preview'}</p></div><button onClick={onClose} aria-label="Close preview"><X/></button></header><div className="secure-preview-body">{resolved.error?<p>{resolved.error}</p>:!resolved.url?<p>Loading preview…</p>:resolved.type.startsWith('image/')?<img src={resolved.url} alt={file.name}/>:resolved.type==='application/pdf'?<object data={resolved.url} type="application/pdf"><p>PDF preview is not supported by this browser.</p></object>:<p>This file format cannot be rendered by the browser. Use the separate Download button to open it locally.</p>}</div></article></div>;
}
