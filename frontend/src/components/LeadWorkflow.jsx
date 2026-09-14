import { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { Check, ChevronDown, Download, Eye, Paperclip, X } from 'lucide-react';
import SecureFilePreview from './SecureFilePreview';

const API = '/api/leads';
const steps = [
  { label: 'Lead Created', types: ['Lead Created'] },
  { label: 'Assigned', types: ['Assignment'] },
  { label: 'Initial Contact', types: ['Contact', 'Initial Contact'] },
  { label: 'Meeting', types: ['Meeting'] },
  { label: 'Brief', types: ['Brief'] },
  { label: 'Design Request', types: ['Design Request'] },
  { label: 'Design Creation', types: [] },
  { label: 'Client Review', types: [] },
  { label: 'Design Approved', types: ['Design Approved'] },
  { label: 'Converted', types: ['Conversion'] },
];

const workflowIndex = (lead) => {
  if (lead.status === 'Converted') return 9;
  if (lead.status === 'Design Approved' || lead.design_stage === 'Design Approved') return 9;
  if (lead.design_stage === 'Client Review') return 7;
  if (lead.status === 'Design Request') return 6;
  return ({ New: 1, Assigned: 2, Contacted: 3, 'Follow-up': 3, 'Meeting Scheduled': 4, Brief: 5, Lost: 3 }[lead.status] ?? 0);
};

const emptyBrief = { open_sides:1, design_requirements:'', branding_requirements:'', budget:'', required_delivery_date:'', client_objectives:'', brand_guidelines:'', product_information:'', counters:0, meeting_rooms:0, storage_requirements:'', display_units:0, tv_led_requirements:'', reception_desk:false, lighting_requirements:'', furniture_requirements:'', special_structures:'', previous_booth_references:'' };
const localToday=()=>{const now=new Date();now.setMinutes(now.getMinutes()-now.getTimezoneOffset());return now.toISOString().slice(0,10)};

export default function LeadWorkflow({ lead: initialLead, executives, config, onClose, onUpdated }) {
  const [lead, setLead] = useState(initialLead);
  const [activities, setActivities] = useState([]);
  const [attachments, setAttachments] = useState([]);
  const [brief, setBrief] = useState(emptyBrief);
  const briefDirty = useRef(false);
  const [briefFile, setBriefFile] = useState(null);
  const [previewFile, setPreviewFile] = useState(null);
  const [summary, setSummary] = useState('');
  const [dateTime, setDateTime] = useState('');
  const [assignedId, setAssignedId] = useState(initialLead.assigned_executive_id || '');
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [openSteps, setOpenSteps] = useState(() => new Set([0, workflowIndex(initialLead)]));
  const current = workflowIndex(lead);

  const refresh = async () => {
    try {
      const [leadResult, activityResult, attachmentResult, briefResult] = await Promise.all([
        axios.get(`${API}/${lead.id}`, config()),
        axios.get(`${API}/${lead.id}/activities`, config()),
        axios.get(`${API}/${lead.id}/attachments`, config()),
        axios.get(`${API}/${lead.id}/brief`, config()),
      ]);
      setLead(leadResult.data);
      setActivities(activityResult.data);
      setAttachments(attachmentResult.data);
      if (!briefDirty.current) setBrief({...emptyBrief,...(briefResult.data.brief||{})});
      setBriefFile(briefResult.data.file);
      onUpdated();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to refresh this lead workflow.');
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(refresh, 0);
    const live = window.setInterval(refresh, 3000);
    return () => { window.clearTimeout(timer); window.clearInterval(live); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!file) return undefined;
    const timer = window.setTimeout(async () => {
      try {
        const body = new FormData();
        body.append('attachment', file.file);
        body.append('category', file.category);
        await axios.post(`${API}/${lead.id}/attachments`, body, config());
        setFile(null);
        await refresh();
      } catch (requestError) {
        setError(requestError.response?.data?.detail || 'Unable to upload document.');
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [file]); // eslint-disable-line react-hooks/exhaustive-deps

  const record = (type, description) => axios.post(`${API}/${lead.id}/activities`, { activity_type: type, description }, config());
  const advance = async (nextStatus, type, description) => {
    setError('');
    try {
      if (description) await record(type, description);
      await axios.patch(`${API}/${lead.id}`, { status: nextStatus }, config());
      setSummary('');
      setDateTime('');
      setOpenSteps((value) => new Set([...value, current, current + 1]));
      await refresh();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to complete this step.');
    }
  };
  const assign = async () => {
    try {
      await axios.post(`${API}/${lead.id}/assign`, { executive_id: assignedId ? Number(assignedId) : null }, config());
      setOpenSteps((value) => new Set([...value, 1, 2]));
      await refresh();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to assign lead.');
    }
  };
  const createDesignRequest = async () => {
    setError('');
    try {
      await axios.post(`/api/designs/from-lead/${lead.id}`, {}, config());
      setSummary('');
      await refresh();
    } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to create design request.'); }
  };
  const saveBrief = async (event) => {
    event.preventDefault(); setError('');
    try {
      const body=new FormData();
      body.append('brief',JSON.stringify({...brief,budget:brief.budget===''?null:Number(brief.budget)}));
      await axios.put(`${API}/${lead.id}/brief`,body,config());
      briefDirty.current=false;
      setOpenSteps(value=>new Set([...value,4,5]));await refresh();
    } catch(requestError){setError(requestError.response?.data?.detail||'Unable to save the Brief.');}
  };
  const briefAction=async(downloadFile=false)=>{
    const url=`${API}/${lead.id}/brief/file${downloadFile?'?download=true':''}`;
    if(!downloadFile){setPreviewFile({name:briefFile.name,category:'Sales Brief',content_type:briefFile.content_type,url});return;}
    try{const response=await axios.get(url,{...config(),responseType:'blob'});const blobUrl=URL.createObjectURL(response.data);const link=document.createElement('a');link.href=blobUrl;link.download=briefFile.name;link.click();setTimeout(()=>URL.revokeObjectURL(blobUrl),1000);}catch{setError('Unable to download the Brief file.');}
  };
  const download = async (attachment) => {
    const response = await axios.get(`${API}/${lead.id}/attachments/${attachment.id}/download`, { ...config(), responseType: 'blob' });
    const url = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url; link.download = attachment.name; link.click(); URL.revokeObjectURL(url);
  };
  const toggle = (index) => setOpenSteps((value) => {
    const next = new Set(value);
    if (next.has(index)) next.delete(index); else next.add(index);
    return next;
  });
  const activitiesFor = (step) => activities.filter((item) => step.types.includes(item.type));

  return <div className="lead-modal workflow-modal">
    <section className="workflow-panel">
      <div className="form-head"><div><small>DESIGN LEAD · {lead.lead_id}</small><h3>{lead.company_name}</h3><p>{lead.contact_person || 'No contact'} · {lead.email} · Status: {lead.status} · Sales Executive: {lead.assigned_executive || 'Unassigned'}</p></div><button onClick={onClose}><X size={20}/></button></div>
      {error && <div className="lead-message error">{typeof error === 'string' ? error : JSON.stringify(error)}</div>}
      <div className="workflow-list">{steps.map((step, index) => {
        const completed = lead.status === 'Converted' || index < current;
        const active = lead.status !== 'Converted' && index === current;
        const stepActivities = activitiesFor(step);
        const isOpen = openSteps.has(index);
        const canOpen = completed || active || stepActivities.length > 0;
        return <article key={step.label} className={`workflow-step ${completed ? 'complete' : ''} ${active ? 'current' : ''}`}>
          <div className="step-rail"><span>{completed ? <Check size={15}/> : index + 1}</span></div>
          <div className="step-body">
            <button className="step-title" disabled={!canOpen} onClick={() => canOpen && toggle(index)}><strong>{step.label}</strong><span>{stepActivities[0] && <time>{new Date(stepActivities[0].created_at).toLocaleString()}</time>}{canOpen && <ChevronDown size={15} className={isOpen ? 'open' : ''}/>}</span></button>
            {isOpen && <div className="step-details">
              {index === 0 && <div className="saved-detail"><strong>Creation notes</strong><p>{lead.notes || 'No creation notes were provided.'}</p><small>Created {new Date(lead.created_at).toLocaleString()}{stepActivities[0]?.actor ? ` by ${stepActivities[0].actor}` : ''}</small><label className="workflow-upload"><Paperclip size={14}/> {file?.file?.name || 'Upload a lead document'}<input type="file" onChange={(event) => setFile(event.target.files[0] ? {file:event.target.files[0],category:'Lead Document'} : null)}/></label></div>}
              {stepActivities.map((item) => <div className="saved-detail" key={item.id}><strong>{item.type}</strong><p>{item.description}</p><small>{new Date(item.created_at).toLocaleString()} · {item.actor}</small></div>)}
              {completed && index > 0 && stepActivities.length === 0 && <div className="saved-detail muted"><p>Completed as part of an imported or historical workflow. No individual notes were recorded.</p></div>}
              {active && index === 1 && <div className="step-form"><select value={assignedId} onChange={(event) => setAssignedId(event.target.value)}><option value="">Not assigned</option>{executives.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><button onClick={assign} disabled={!assignedId}>Assign & continue</button></div>}
              {active && index === 2 && <StepSummary value={summary} setValue={setSummary} placeholder="Initial contact summary" action="Complete initial contact" onClick={() => advance('Contacted', 'Contact', summary)}/>} 
              {active && index === 3 && <div className="step-form stacked"><input type="datetime-local" value={dateTime} onChange={(event) => setDateTime(event.target.value)}/><textarea placeholder="Meeting notes" value={summary} onChange={(event) => setSummary(event.target.value)}/><label className="workflow-upload"><Paperclip size={14}/>{file?.file?.name || 'Attach meeting document'}<input type="file" onChange={(event) => setFile(event.target.files[0] ? {file:event.target.files[0],category:'Meeting Notes'} : null)}/></label><button onClick={() => advance('Meeting Scheduled', 'Meeting', `${summary} · ${dateTime}`)}>Complete meeting</button></div>}
              {active && index === 4 && <BriefForm brief={brief} setBrief={value=>{briefDirty.current=true;setBrief(value)}} briefFile={briefFile} onSubmit={saveBrief} onPreview={()=>briefAction(false)} onDownload={()=>briefAction(true)}/>}
              {completed && index===4 && briefFile&&<BriefFile file={briefFile} onPreview={()=>briefAction(false)} onDownload={()=>briefAction(true)}/>}
              {active && index === 5 && <div className="step-form stacked"><p>The completed structured Brief and its generated PDF will be transferred to the Design Team.</p><button onClick={createDesignRequest}>Create design request</button></div>}
              {lead.status==='Design Request' && (index===6||index===7) && <div className="saved-detail"><strong>{lead.design_stage || 'New Request'}</strong><p>The request is managed in Design Requests. The Design Team received the structured Sales Brief and its generated PDF automatically.</p></div>}
              {lead.status==='Design Approved' && index===8 && <div className="saved-detail"><p>The client approved the final design.</p></div>}
              {index===9 && lead.status==='Converted' && <div className="saved-detail"><strong>Converted</strong><p>The approved Design Lead has been converted to a Design Client.</p></div>}
              {lead.status === 'Lost' && index === 3 && <p className="lost-message">Lead closed as Lost</p>}
              {(index === 3 || index === 0) && attachments.length > 0 && <div className="step-files"><strong>Documents</strong>{attachments.filter(item=>item.id!==briefFile?.id).map((item) => <button key={item.id} onClick={() => download(item)}><Download size={14}/>{item.name}<small>{new Date(item.created_at).toLocaleString()}</small></button>)}</div>}
            </div>}
          </div>
        </article>;
      })}</div>
    </section>{previewFile&&<SecureFilePreview file={previewFile} onClose={()=>setPreviewFile(null)}/>}
  </div>;
}

function StepSummary({ value, setValue, placeholder, action, onClick }) {
  return <div className="step-form stacked"><textarea required placeholder={placeholder} value={value} onChange={(event) => setValue(event.target.value)}/><button disabled={!value.trim()} onClick={onClick}>{action}</button></div>;
}

function BriefFile({file,onPreview,onDownload}){
  return <div className="brief-file"><div><strong>{file.name}</strong><small>{Math.max(1,Math.round(file.size_bytes/1024))} KB · Uploaded {new Date(file.created_at).toLocaleString()}</small></div>{file.can_preview&&<button type="button" onClick={onPreview}><Eye size={14}/> View / Preview</button>}<button type="button" onClick={onDownload}><Download size={14}/> Download</button></div>;
}

function BriefForm({brief,setBrief,briefFile,onSubmit,onPreview,onDownload}){
  const field=(key,value)=>setBrief({...brief,[key]:value});
  return <form className="lead-brief-form" onSubmit={onSubmit}>
    <label>Client objectives *<textarea required value={brief.client_objectives||''} onChange={e=>field('client_objectives',e.target.value)}/></label>
    <label>Design requirements *<textarea required value={brief.design_requirements||''} onChange={e=>field('design_requirements',e.target.value)}/></label>
    <label>Branding requirements<textarea value={brief.branding_requirements||''} onChange={e=>field('branding_requirements',e.target.value)}/></label>
    <label>Brand guidelines<textarea value={brief.brand_guidelines||''} onChange={e=>field('brand_guidelines',e.target.value)}/></label>
    <label>Product / service information<textarea value={brief.product_information||''} onChange={e=>field('product_information',e.target.value)}/></label>
    <label>Required delivery *<input required min={localToday()} type="date" value={brief.required_delivery_date||''} onChange={e=>field('required_delivery_date',e.target.value)}/></label>
    <label>Budget<input min="0" type="number" value={brief.budget??''} onChange={e=>field('budget',e.target.value)}/></label>
    <label>Open sides *<input required min="1" max="4" type="number" value={brief.open_sides} onChange={e=>field('open_sides',Number(e.target.value))}/></label>
    <label>Counters<input min="0" type="number" value={brief.counters} onChange={e=>field('counters',Number(e.target.value))}/></label>
    <label>Meeting rooms<input min="0" type="number" value={brief.meeting_rooms} onChange={e=>field('meeting_rooms',Number(e.target.value))}/></label>
    <label>Display units<input min="0" type="number" value={brief.display_units} onChange={e=>field('display_units',Number(e.target.value))}/></label>
    <label className="brief-check"><input type="checkbox" checked={brief.reception_desk} onChange={e=>field('reception_desk',e.target.checked)}/> Reception desk required</label>
    <label>Storage requirements<textarea value={brief.storage_requirements||''} onChange={e=>field('storage_requirements',e.target.value)}/></label>
    <label>TV / LED requirements<textarea value={brief.tv_led_requirements||''} onChange={e=>field('tv_led_requirements',e.target.value)}/></label>
    <label>Lighting requirements<textarea value={brief.lighting_requirements||''} onChange={e=>field('lighting_requirements',e.target.value)}/></label>
    <label>Furniture<textarea value={brief.furniture_requirements||''} onChange={e=>field('furniture_requirements',e.target.value)}/></label>
    <label>Special structures<textarea value={brief.special_structures||''} onChange={e=>field('special_structures',e.target.value)}/></label>
    <label>Previous booth references<textarea value={brief.previous_booth_references||''} onChange={e=>field('previous_booth_references',e.target.value)}/></label>
    {briefFile&&<BriefFile file={briefFile} onPreview={onPreview} onDownload={onDownload}/>}
    <p className="brief-generation-note">A PDF will be generated automatically from these fields and attached to this lead.</p>
    <button className="brief-save">Save Brief and continue</button>
  </form>;
}
