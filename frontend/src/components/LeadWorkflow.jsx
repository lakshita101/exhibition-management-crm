import { useEffect, useState } from 'react';
import axios from 'axios';
import { Check, ChevronDown, Download, Paperclip, X } from 'lucide-react';

const API = 'http://localhost:8000/api/leads';
const steps = [
  { label: 'Lead Created', types: ['Lead Created'] },
  { label: 'Assigned', types: ['Assignment'] },
  { label: 'Initial Contact', types: ['Contact', 'Initial Contact'] },
  { label: 'Follow-up', types: ['Follow-up', 'Follow-up Completed'] },
  { label: 'Meeting', types: ['Meeting'] },
  { label: 'Proposal', types: ['Proposal'] },
  { label: 'Negotiation', types: ['Negotiation'] },
  { label: 'Won', types: ['Outcome'] },
  { label: 'Converted to Client', types: ['Conversion'] },
];
const statusIndex = { New: 1, Assigned: 2, Contacted: 3, 'Follow-up': 4, 'Meeting Scheduled': 5, 'Proposal Sent': 6, Negotiation: 7, Won: 8, Converted: 9, Lost: -1 };

export default function LeadWorkflow({ lead: initialLead, executives, config, onClose, onUpdated }) {
  const [lead, setLead] = useState(initialLead);
  const [activities, setActivities] = useState([]);
  const [attachments, setAttachments] = useState([]);
  const [summary, setSummary] = useState('');
  const [dateTime, setDateTime] = useState('');
  const [assignedId, setAssignedId] = useState(initialLead.assigned_executive_id || '');
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [openSteps, setOpenSteps] = useState(() => new Set([0, statusIndex[initialLead.status] ?? 0]));
  const current = statusIndex[lead.status] ?? 0;

  const refresh = async () => {
    const [leadResult, activityResult, attachmentResult] = await Promise.all([
      axios.get(`${API}/${lead.id}`, config()),
      axios.get(`${API}/${lead.id}/activities`, config()),
      axios.get(`${API}/${lead.id}/attachments`, config()),
    ]);
    setLead(leadResult.data);
    setActivities(activityResult.data);
    setAttachments(attachmentResult.data);
    onUpdated();
  };

  useEffect(() => {
    const timer = window.setTimeout(refresh, 0);
    return () => window.clearTimeout(timer);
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
  const followUp = async () => {
    if (!dateTime) return setError('Choose a follow-up date and time.');
    try {
      await axios.post(`${API}/${lead.id}/followups`, { due_at: dateTime, notes: summary }, config());
      await axios.patch(`${API}/${lead.id}`, { status: 'Follow-up' }, config());
      setSummary(''); setDateTime(''); await refresh();
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to schedule follow-up.');
    }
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
      <div className="form-head"><div><h3>{lead.lead_id} workflow</h3><p>{lead.company_name} · {lead.assigned_executive || 'Unassigned'}</p></div><button onClick={onClose}><X size={20}/></button></div>
      {error && <div className="lead-message error">{typeof error === 'string' ? error : JSON.stringify(error)}</div>}
      <div className="workflow-list">{steps.map((step, index) => {
        const completed = lead.status === 'Converted' || index < current;
        const active = index === current;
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
              {active && index === 3 && <div className="step-form stacked"><input type="datetime-local" value={dateTime} onChange={(event) => setDateTime(event.target.value)}/><textarea placeholder="Follow-up notes" value={summary} onChange={(event) => setSummary(event.target.value)}/><button onClick={followUp}>Schedule & continue</button></div>}
              {active && index === 4 && <div className="step-form stacked"><input type="datetime-local" value={dateTime} onChange={(event) => setDateTime(event.target.value)}/><textarea placeholder="Meeting notes" value={summary} onChange={(event) => setSummary(event.target.value)}/><label className="workflow-upload"><Paperclip size={14}/>{file?.name || 'Attach meeting document'}<input type="file" onChange={(event) => setFile(event.target.files[0] || null)}/></label><button onClick={() => advance('Meeting Scheduled', 'Meeting', `${summary} · ${dateTime}`)}>Complete meeting</button></div>}
              {active && index === 5 && <div className="proposal-step"><label className="workflow-upload"><Paperclip size={14}/>{file?.name || 'Attach proposal document'}<input type="file" accept=".pdf,.docx,.xlsx,.jpg,.jpeg,.png" onChange={(event) => setFile(event.target.files[0] || null)}/></label><StepSummary value={summary} setValue={setSummary} placeholder="Proposal details" action="Proposal sent" onClick={() => advance('Proposal Sent', 'Proposal', summary)}/></div>} 
              {active && index === 6 && <StepSummary value={summary} setValue={setSummary} placeholder="Negotiation summary" action="Complete negotiation" onClick={() => advance('Negotiation', 'Negotiation', summary)}/>} 
              {active && index === 7 && <div className="step-form decision"><button className="won" onClick={() => advance('Won', 'Outcome', 'Lead marked as Won')}>Won</button><button className="lost" onClick={() => advance('Lost', 'Outcome', 'Lead marked as Lost')}>Lost</button></div>}
              {lead.status === 'Lost' && index === 7 && <p className="lost-message">Lead closed as Lost</p>}
              {(index === 4 || index === 5 || index === 0) && attachments.length > 0 && <div className="step-files"><strong>Documents</strong>{attachments.map((item) => <button key={item.id} onClick={() => download(item)}><Download size={14}/>{item.name}<small>{new Date(item.created_at).toLocaleString()}</small></button>)}</div>}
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
