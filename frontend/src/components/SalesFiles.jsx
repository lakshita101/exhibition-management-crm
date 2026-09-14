import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { Download, Eye, Search } from 'lucide-react';
import SecureFilePreview from './SecureFilePreview';
import './SalesFiles.css';

const API='/api/sales-files';
const size=value=>value>=1048576?`${(value/1048576).toFixed(1)} MB`:`${Math.max(1,Math.round(value/1024))} KB`;

export default function SalesFiles(){
  const [rows,setRows]=useState([]),[options,setOptions]=useState({categories:[],leads:[]});
  const [filters,setFilters]=useState({search:'',category:'',lead_id:''});
  const [previewFile,setPreviewFile]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState('');
  const config=useCallback(()=>({headers:{Authorization:`Bearer ${localStorage.getItem('token')||sessionStorage.getItem('token')}`}}),[]);
  const load=useCallback(async()=>{setLoading(true);try{const params={search:filters.search||undefined,category:filters.category||undefined,lead_id:filters.lead_id||undefined};const [files,opts]=await Promise.all([axios.get(API,{...config(),params}),axios.get(`${API}/options`,config())]);setRows(files.data);setOptions(opts.data);setError('')}catch(e){setError(e.response?.data?.detail||'Unable to load sales files.')}finally{setLoading(false)}},[config,filters]);
  useEffect(()=>{const timer=setTimeout(load,filters.search?250:0);return()=>clearTimeout(timer)},[load,filters.search]);
  const preview=row=>setPreviewFile({name:row.name,category:`${row.category} · ${row.contact_person||row.company_name}`,content_type:row.content_type,url:`${API}/${row.attachment_id}/file`});
  const download=async row=>{try{const {data}=await axios.get(`${API}/${row.attachment_id}/file`,{...config(),params:{download:true},responseType:'blob'});const url=URL.createObjectURL(data);const link=document.createElement('a');link.href=url;link.download=row.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),30000)}catch(e){setError(e.response?.data?.detail||'Unable to download this file.')}};
  return <section className="sales-files-module"><header><div><p>LEAD DOCUMENT MANAGEMENT</p><h2>Sales file library</h2><span>Briefs, meeting notes, and documents uploaded through the Lead Funnel.</span></div></header>
    {error&&<div className="sales-files-alert">{String(error)}</div>}
    <div className="sales-files-filters"><label><Search size={17}/><input placeholder="Search meeting notes, file, contact, or company" value={filters.search} onChange={e=>setFilters({...filters,search:e.target.value})}/></label><select value={filters.category} onChange={e=>setFilters({...filters,category:e.target.value})}><option value="">All content types</option>{options.categories.map(x=><option key={x}>{x}</option>)}</select><select value={filters.lead_id} onChange={e=>setFilters({...filters,lead_id:e.target.value})}><option value="">All leads</option>{options.leads.map(x=><option key={x.id} value={x.id}>{x.contact_person||'Contact not specified'} · {x.name}{x.code?` · ${x.code}`:''}</option>)}</select></div>
    <div className="sales-files-table"><table><thead><tr><th>Lead content</th><th>Type</th><th>Lead / company</th><th>Recorded by</th><th>Actions</th></tr></thead><tbody>{rows.map(row=><tr key={row.id}><td><strong>{row.name}</strong>{row.notes?<p className="meeting-note-text">{row.notes}</p>:<small>{size(row.size_bytes)}</small>}{row.meeting_at&&<small>Meeting date/time: {new Date(row.meeting_at).toLocaleString()}</small>}</td><td><span className="sales-file-type">{row.category}</span></td><td><strong>{row.contact_person||'Contact not specified'}</strong><small>{row.company_name}</small>{row.lead_code&&<small>{row.lead_code}</small>}</td><td>{row.uploaded_by}<small>{new Date(`${row.created_at}Z`).toLocaleString()}</small></td><td><div className="sales-file-actions">{row.can_preview&&<button title="Preview" onClick={()=>preview(row)}><Eye size={16}/></button>}{row.record_type==='file'&&<button title="Download" onClick={()=>download(row)}><Download size={16}/></button>}</div></td></tr>)}{!rows.length&&<tr><td colSpan="5" className="sales-files-empty">{loading?'Loading sales files…':'No lead documents or meeting details match this view.'}</td></tr>}</tbody></table></div>
    {previewFile&&<SecureFilePreview file={previewFile} onClose={()=>setPreviewFile(null)}/>}</section>;
}
