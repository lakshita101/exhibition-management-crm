import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Eye, FileText, Plus, RefreshCw, Send, X } from 'lucide-react';
import SecureFilePreview from './SecureFilePreview';
import './CommunicationManagement.css';

const API='/api/communications';
const blank=()=>({channel:'Email',message_type:'Quotation',client_id:'',recipient_name:'',recipient_address:'',subject:'',body:'',related_module:'',related_record_id:'',attachment:null,scheduled_at:'',meeting_start_at:'',meeting_end_at:'',send_now:true});
const stamp=value=>value?new Date(`${value}Z`).toLocaleString():'—';
const errorDetail=e=>{const detail=e.response?.data?.detail;return Array.isArray(detail)?detail.map(x=>x.msg.replace(/^Value error,\s*/,'')).join(' · '):detail||e.message||'Request failed.'};

export default function CommunicationManagement(){
  const [rows,setRows]=useState([]),[options,setOptions]=useState({types:{Email:[],WhatsApp:[]},statuses:[],clients:[],message_templates:[],whatsapp_available:false,whatsapp_webhook_configured:false,whatsapp_template_configured:false});
  const [filters,setFilters]=useState({channel:'',status:''}),[form,setForm]=useState(blank()),[show,setShow]=useState(false),[preview,setPreview]=useState(null);
  const [message,setMessage]=useState(''),[error,setError]=useState(''),[modalError,setModalError]=useState(''),[saving,setSaving]=useState(false);
  const config=useCallback(()=>({headers:{Authorization:`Bearer ${localStorage.getItem('token')||sessionStorage.getItem('token')}`}}),[]);
  const load=useCallback(async()=>{try{const fresh=Date.now();const [list,opts]=await Promise.all([axios.get(API,{...config(),params:{channel:filters.channel||undefined,status:filters.status||undefined,_t:fresh}}),axios.get(`${API}/options`,{...config(),params:{_t:fresh}})]);setRows(list.data);setOptions(opts.data);setError('')}catch(e){setError(errorDetail(e))}},[config,filters]);
  useEffect(()=>{const first=setTimeout(load,0),timer=setInterval(load,3000);return()=>{clearTimeout(first);clearInterval(timer)}},[load]);

  const canPreviewAttachment=useMemo(()=>form.attachment&&(['application/pdf','image/jpeg','image/png'].includes(form.attachment.type)||/\.(pdf|jpe?g|png)$/i.test(form.attachment.name)),[form.attachment]);

  const selectClient=id=>{const client=options.clients.find(x=>x.id===Number(id));setForm(current=>({...current,client_id:id,recipient_name:client?.name||'',recipient_address:current.channel==='Email'?client?.email||'':client?.phone||''}))};
  const changeChannel=channel=>{const client=options.clients.find(x=>x.id===Number(form.client_id));setForm(current=>({...current,channel,message_type:options.types[channel]?.[0]||'',recipient_address:channel==='Email'?client?.email||'':client?.phone||'',subject:channel==='Email'?current.subject:''}));setModalError('')};
  const openDocument=()=>form.attachment&&setPreview({localFile:form.attachment,name:form.attachment.name,content_type:form.attachment.type,category:'Communication attachment'});

  const save=async event=>{event.preventDefault();setSaving(true);setModalError('');try{const {attachment,...values}=form;const payload={...values,client_id:form.client_id?Number(form.client_id):null,related_record_id:form.related_record_id?Number(form.related_record_id):null,document_id:null,scheduled_at:form.scheduled_at?new Date(form.scheduled_at).toISOString():null,meeting_start_at:form.meeting_start_at?new Date(form.meeting_start_at).toISOString():null,meeting_end_at:form.meeting_end_at?new Date(form.meeting_end_at).toISOString():null};let response;if(attachment){const multipart=new FormData();multipart.append('payload',JSON.stringify(payload));multipart.append('attachment',attachment);response=await axios.post(`${API}/with-attachment`,multipart,config())}else response=await axios.post(API,payload,config());const {data}=response;setMessage(`${data.communication_id} ${data.status.toLowerCase()}.`);setError('');setShow(false);setForm(blank());await load()}catch(e){setModalError(errorDetail(e))}finally{setSaving(false)}};
  const action=async(row,name)=>{try{await axios.post(`${API}/${row.id}/${name}`,{},config());setMessage(name==='send'?'Communication queued.':'Communication cancelled.');load()}catch(e){setError(errorDetail(e))}};
  const start=()=>{const fresh=blank();fresh.message_type=options.types.Email?.[0]||'Quotation';setForm(fresh);setModalError('');setShow(true)};

  return <section className="communication-module">
    <header><div><p>COMMUNICATION MANAGEMENT</p><h2>Email & WhatsApp center</h2></div><button onClick={start}><Plus/> New message</button></header>
    {message&&<div className="comm-alert success">{message}</div>}{error&&<div className="comm-alert error">{String(error)}</div>}{options.whatsapp_available&&!options.whatsapp_webhook_configured&&<div className="comm-alert error">WhatsApp status webhook is not configured. Meta can accept messages, but Sent, Delivered, Read, and asynchronous delivery errors cannot update in the CRM.</div>}
    <div className="comm-filters"><select value={filters.channel} onChange={e=>setFilters({...filters,channel:e.target.value})}><option value="">All channels</option><option>Email</option><option>WhatsApp</option></select><select value={filters.status} onChange={e=>setFilters({...filters,status:e.target.value})}><option value="">All statuses</option>{options.statuses.map(x=><option key={x}>{x}</option>)}</select><button onClick={()=>load()}><RefreshCw/> Refresh</button></div>
    <div className="comm-table"><table><thead><tr><th>Message</th><th>Recipient</th><th>Channel</th><th>Related record</th><th>Status</th><th>Delivery timeline</th><th>Actions</th></tr></thead><tbody>{rows.map(row=><tr key={row.id}><td><strong>{row.subject||row.message_type}</strong><small>{row.communication_id} · {row.message_type}</small></td><td>{row.recipient_name||'—'}<small>{row.recipient}</small></td><td>{row.channel}</td><td>{row.related_module||'—'}<small>{row.client||row.related_record_id||'—'}</small></td><td><span className={`comm-status ${row.status.toLowerCase()}`}>{row.status}</span>{row.error&&<small className="comm-error">{row.error}</small>}</td><td>{stamp(row.created_at)}<small>Sent: {stamp(row.sent_at)}</small><small>Delivered: {stamp(row.delivered_at)}</small><small>Read: {stamp(row.read_at)}</small></td><td><div>{['Draft','Failed'].includes(row.status)&&<button onClick={()=>action(row,'send')}><Send/> {row.status==='Failed'?'Retry':'Send'}</button>}{['Draft','Scheduled','Queued'].includes(row.status)&&<button onClick={()=>action(row,'cancel')}>Cancel</button>}</div></td></tr>)}{!rows.length&&<tr><td colSpan="7" className="comm-empty">No communications recorded.</td></tr>}</tbody></table></div>

    {show&&<div className="comm-modal"><form onSubmit={save}><header><h3>New communication</h3><button type="button" onClick={()=>setShow(false)}><X/></button></header>{modalError&&<div className="comm-modal-error">{String(modalError)}</div>}<div className="comm-form">
      <label>Channel *<select value={form.channel} onChange={e=>changeChannel(e.target.value)}><option>Email</option><option disabled={!options.whatsapp_available}>WhatsApp{options.whatsapp_available?'':' · Not configured'}</option></select></label>
      {form.channel==='WhatsApp'&&!options.whatsapp_template_configured&&<div className="comm-modal-error wide">No approved Meta template is configured. Free-form messages only deliver while the client’s 24-hour WhatsApp service window is open.</div>}
      <label>Message type *<select required value={form.message_type} onChange={e=>setForm({...form,message_type:e.target.value})}>{(options.types[form.channel]||[]).map(x=><option key={x}>{x}</option>)}</select></label>
      {form.channel==='WhatsApp'&&<label>Saved message template<select value="" onChange={e=>{const selected=options.message_templates.find(x=>x.id===Number(e.target.value));if(selected)setForm({...form,body:selected.body,subject:selected.subject||form.subject})}}><option value="">Write a new message</option>{options.message_templates.map(x=><option value={x.id} key={x.id}>{x.name}</option>)}</select></label>}
      <label>Client *<select required value={form.client_id} onChange={e=>selectClient(e.target.value)}><option value="">Select client</option>{options.clients.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
      <label>Recipient name<input readOnly value={form.recipient_name}/><small>Taken from the selected client record.</small></label>
      <label>{form.channel==='Email'?'Saved email address':'Saved WhatsApp number'} *<input readOnly required type={form.channel==='Email'?'email':'tel'} value={form.recipient_address}/><small>Update this contact in My Clients if it is incorrect.</small></label>
      {form.channel==='Email'&&<label>Subject *<input required value={form.subject} onChange={e=>setForm({...form,subject:e.target.value})}/></label>}
      <label>Related module<input placeholder="Quotation, Invoice, Lead…" value={form.related_module} onChange={e=>setForm({...form,related_module:e.target.value})}/></label>
      <label>Related record ID<input type="number" min="1" value={form.related_record_id} onChange={e=>setForm({...form,related_record_id:e.target.value})}/></label>
      <label>Upload document<input type="file" accept=".pdf,.docx,.xlsx,.jpg,.jpeg,.png,.zip" onChange={e=>setForm({...form,attachment:e.target.files?.[0]||null})}/><small>Select a file directly from your device.</small></label>
      <label>Schedule date and time<input type="datetime-local" min={new Date().toISOString().slice(0,16)} value={form.scheduled_at} onChange={e=>setForm({...form,scheduled_at:e.target.value,send_now:!e.target.value})}/></label>
      {form.attachment&&<div className="attachment-preview wide"><FileText/><span><strong>{form.attachment.name}</strong><small>{form.attachment.type||'Document'} · {Math.max(1,Math.round(form.attachment.size/1024))} KB</small></span>{canPreviewAttachment&&<button type="button" onClick={openDocument}><Eye/> Preview</button>}<button type="button" onClick={()=>setForm({...form,attachment:null})}>Remove</button></div>}
      <label className="wide">Message *<textarea required value={form.body} onChange={e=>setForm({...form,body:e.target.value})}/></label>
    </div><footer><button type="button" onClick={()=>setShow(false)}>Cancel</button><button disabled={saving}>{saving?'Saving…':form.scheduled_at?'Schedule message':'Send message'}</button></footer></form></div>}
    {preview&&<SecureFilePreview file={preview} onClose={()=>setPreview(null)}/>}
  </section>;
}
