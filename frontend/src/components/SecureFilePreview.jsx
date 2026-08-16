import { useEffect, useState } from 'react';
import axios from 'axios';
import { X } from 'lucide-react';
import './SecureFilePreview.css';

export default function SecureFilePreview({ file, onClose }) {
  const [preview,setPreview]=useState({url:'',type:'',error:''});
  useEffect(()=>{let active=true,url='';axios.get(file.url,{headers:{Authorization:`Bearer ${localStorage.getItem('token')||sessionStorage.getItem('token')}`},responseType:'blob'}).then(({data})=>{url=URL.createObjectURL(data);if(active)setPreview({url,type:file.content_type||data.type,error:''});}).catch(()=>active&&setPreview({url:'',type:'',error:'Preview could not be loaded.'}));return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[file]);
  return <div className="secure-preview" role="dialog" aria-modal="true"><article><header><div><h3>{file.name}</h3><p>{file.category||'Document preview'}</p></div><button onClick={onClose} aria-label="Close preview"><X/></button></header><div className="secure-preview-body">{preview.error?<p>{preview.error}</p>:!preview.url?<p>Loading preview…</p>:preview.type.startsWith('image/')?<img src={preview.url} alt={file.name}/>:preview.type==='application/pdf'?<object data={preview.url} type="application/pdf"><p>PDF preview is not supported by this browser.</p></object>:<p>This file format cannot be rendered by the browser. Use the separate Download button to open it locally.</p>}</div></article></div>;
}
