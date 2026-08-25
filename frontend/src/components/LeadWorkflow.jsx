import { useEffect, useState } from 'react';
import axios from 'axios';
import { Check, ChevronDown, Download, Paperclip, X } from 'lucide-react';

const API = 'http://localhost:8000/api/leads';
const steps = [
  { label: 'Lead Created', types: ['Lead Created'] },
  { label: 'Assigned', types: ['Assignment'] },
  { label: 'Initial Contact', types: ['Contact', 'Initial Contact'] },
  { label: 'Meeting', types: ['Meeting'] },
  { label: 'Design Request', types: ['Design Request'] },
  { label: 'Design Creation', types: [] },
  { label: 'Client Review', types: [] },
  { label: 'Design Approved', types: ['Design Approved'] },
  { label: 'Converted', types: ['Conversion'] },
];

const workflowIndex = (lead) => {
  if (lead.status === 'Converted') return 8;
  if (lead.status === 'Design Approved' || lead.design_stage === 'Design Approved') return 8;
  if (lead.design_stage === 'Client Review') return 6;
  if (lead.status === 'Design Request') return 5;
  return ({ New: 1, Assigned: 2, Contacted: 3, 'Follow-up': 3, 'Meeting Scheduled': 4, Lost: 3 }[lead.status] ?? 0);
};

export default function LeadWorkflow({ lead: initialLead, executives, config, onClose, onUpdated }) {
  const [lead, setLead] = useState(initialLead);
  const [activities, setActivities] = useState([]);
  const [attachments, setAttachments] = useState([]);
  const [summary, setSummary] = useState('');
  const [dateTime, setDateTime] = useState('');
  const [assignedId, setAssignedId] = useState(initialLead.assigned_executive_id || '');
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [openSteps, setOpenSteps] = useState(() => new Set([0, workflowIndex(initialLead)]));
  const current = workflowIndex(lead);

  const refresh = async () => {
    try {
      const [leadResult, activityResult, attachmentResult] = await Promise.all([
        axios.get(`${API}/${lead.id}`, config()),
        axios.get(`${API}/${lead.id}/activities`, config()),
        axios.get(`${API}/${lead.id}/attachments`, config()),
      ]);
      setLead(leadResult.data);
      setActivities(activityResult.data);
      setAttachments(attachmentResult.data);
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
        body.append('attachment', file);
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
      await axios.post(`http://localhost:8000/api/designs/from-lead/${lead.id}`, { requirements: summary || lead.notes || 'Design brief to be completed' }, config());
      setSummary('');
      await refresh();
    } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to create design request.'); }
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
              {index === 0 && <div className="saved-detail"><strong>Creation notes</strong><p>{lead.notes || 'No creation notes were provided.'}</p><small>Created {new Date(lead.created_at).toLocaleString()}{stepActivities[0]?.actor ? ` by ${stepActivities[0].actor}` : ''}</small><label className="workflow-upload"><Paperclip size={14}/> {file?.name || 'Upload a lead document'}<input type="file" onChange={(event) => setFile(event.target.files[0] || null)}/></label></div>}
              {stepActivities.map((item) => <div className="saved-detail" key={item.id}><strong>{item.type}</strong><p>{item.description}</p><small>{new Date(item.created_at).toLocaleString()} · {item.actor}</small></div>)}
              {completed && index > 0 && stepActivities.length === 0 && <div className="saved-detail muted"><p>Completed as part of an imported or historical workflow. No individual notes were recorded.</p></div>}
              {active && index === 1 && <div className="step-form"><select value={assignedId} onChange={(event) => setAssignedId(event.target.value)}><option value="">Not assigned</option>{executives.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><button onClick={assign} disabled={!assignedId}>Assign & continue</button></div>}
              {active && index === 2 && <StepSummary value={summary} setValue={setSummary} placeholder="Initial contact summary" action="Complete initial contact" onClick={() => advance('Contacted', 'Contact', summary)}/>} 
              {active && index === 3 && <div className="step-form stacked"><input type="datetime-local" value={dateTime} onChange={(event) => setDateTime(event.target.value)}/><textarea placeholder="Meeting notes" value={summary} onChange={(event) => setSummary(event.target.value)}/><label className="workflow-upload"><Paperclip size={14}/>{file?.name || 'Attach meeting document'}<input type="file" onChange={(event) => setFile(event.target.files[0] || null)}/></label><button onClick={() => advance('Meeting Scheduled', 'Meeting', `${summary} · ${dateTime}`)}>Complete meeting</button></div>}
              {active && index === 4 && <div className="step-form stacked"><textarea placeholder="Design requirements / brief summary" value={summary} onChange={(event) => setSummary(event.target.value)}/><button onClick={createDesignRequest}>Create design request</button></div>}
              {lead.status==='Design Request' && (index===5||index===6) && <div className="saved-detail"><strong>{lead.design_stage || 'New Request'}</strong><p>The request is managed in Design Requests. The Design Team uploads versions; Sales records client feedback or approval. Change Requests return it to Revision until approved.</p></div>}
              {lead.status==='Design Approved' && index===7 && <div className="saved-detail"><p>The client approved the final design.</p></div>}
              {index===8 && lead.status==='Converted' && <div className="saved-detail"><strong>Converted</strong><p>The approved Design Lead has been converted to a Design Client.</p></div>}
              {lead.status === 'Lost' && index === 3 && <p className="lost-message">Lead closed as Lost</p>}
              {(index === 3 || index === 4 || index === 0) && attachments.length > 0 && <div className="step-files"><strong>Documents</strong>{attachments.map((item) => <button key={item.id} onClick={() => download(item)}><Download size={14}/>{item.name}<small>{new Date(item.created_at).toLocaleString()}</small></button>)}</div>}
            </div>}
          </div>
        </article>;
      })}</div>
    </section>
  </div>;
}

function StepSummary({ value, setValue, placeholder, action, onClick }) {
  return <div className="step-form stacked"><textarea required placeholder={placeholder} value={value} onChange={(event) => setValue(event.target.value)}/><button disabled={!value.trim()} onClick={onClick}>{action}</button></div>;
}
