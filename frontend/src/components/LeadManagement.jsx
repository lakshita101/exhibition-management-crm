import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import axios from 'axios';
import { Activity, Archive, CalendarClock, Download, Edit3, FileSpreadsheet, Paperclip, Plus, Search, Trash2, UserRoundCheck, X } from 'lucide-react';
import './LeadManagement.css';
import LeadWorkflow from './LeadWorkflow';

const API = '/api/leads';
const sources = ['Website', 'Walk-in', 'Referral', 'LinkedIn', 'Facebook', 'Instagram', 'Email Campaign', 'Telephone', 'Trade Show', 'Existing Client'];
const statuses = ['New', 'Assigned', 'Contacted', 'Follow-up', 'Meeting Scheduled', 'Brief', 'Design Request', 'Design Approved', 'Negotiation', 'Won', 'Lost'];
const filterStatuses = [...statuses, 'Converted'];
const nextStatuses = { New: ['Assigned', 'Lost'], Assigned: ['Contacted', 'Lost'], Contacted: ['Follow-up', 'Meeting Scheduled', 'Lost'], 'Follow-up': ['Meeting Scheduled', 'Lost'], 'Meeting Scheduled': ['Brief', 'Lost'], Brief: ['Design Request', 'Lost'], 'Design Request': ['Lost'], 'Design Approved': ['Negotiation', 'Lost'], Negotiation: ['Won', 'Lost'], Active: ['Contacted', 'Follow-up', 'Lost'], Won: [], Lost: [] };
const priorities = ['Low', 'Medium', 'High', 'Urgent'];
const initialForm = { company_name: '', contact_person: '', email: '', mobile_number: '', country: '', city: '', industry: '', lead_source: 'Website', assigned_executive_id: '', priority: 'Medium', status: 'New', expected_revenue: '', follow_up_date: '', notes: '', exhibition: '' };
const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const AssignmentContext = createContext(null);
const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function minimumFollowUp() {
  const value = new Date(Date.now() + 60 * 1000);
  value.setSeconds(0, 0);
  return new Date(value.getTime() - value.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export default function LeadManagement({ user }) {
  const [leads, setLeads] = useState([]);
  const [reminders, setReminders] = useState([]);
  const [showReminders, setShowReminders] = useState(false);
  const [filters, setFilters] = useState({ search: '', status: '', source: '', priority: '', archived: false });
  const [form, setForm] = useState(initialForm);
  const [showForm, setShowForm] = useState(false);
  const [editingLead, setEditingLead] = useState(null);
  const [duplicates, setDuplicates] = useState(null);
  const [activityLead, setActivityLead] = useState(null);
  const [executives, setExecutives] = useState([]);
  const [importErrors, setImportErrors] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [locationApi, setLocationApi] = useState(null);
  const config = useCallback(() => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` } }), []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params = { search: filters.search || undefined, status: filters.status || undefined, source: filters.source || undefined, priority: filters.priority || undefined, archived: filters.archived };
      const [leadResponse, reminderResponse, executiveResponse] = await Promise.all([axios.get(API, { ...config(), params }), axios.get(`${API}/reminders/today`, config()), axios.get(`${API}/options/executives`, config())]);
      setLeads(leadResponse.data); setReminders(reminderResponse.data); setExecutives(executiveResponse.data); setError('');
    } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to load leads.'); }
    finally { setLoading(false); }
  }, [config, filters]);

  useEffect(() => {
    const initialLoad = window.setTimeout(load, 150);
    const liveRefresh = window.setInterval(load, 3000);
    return () => { window.clearTimeout(initialLoad); window.clearInterval(liveRefresh); };
  }, [load]);

  useEffect(() => {
    let active = true;
    import('country-state-city').then((module) => { if (active) setLocationApi(module); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(async () => {
      if (!showForm || (!form.email && !form.mobile_number)) { setDuplicates(null); return; }
      try {
        const { data } = await axios.get(`${API}/duplicates/check`, { ...config(), params: { email: form.email || undefined, mobile: form.mobile_number || undefined, exclude_id: editingLead?.id } });
        setDuplicates(data);
      } catch { setDuplicates(null); }
    }, 350);
    return () => window.clearTimeout(timer);
  }, [config, editingLead, form.email, form.mobile_number, showForm]);

  const save = async (event, allowDuplicateMobile = false) => {
    event?.preventDefault(); setError(''); setMessage('');
    if (!emailPattern.test(form.email)) { setError('Enter a valid email address, for example name@company.com.'); return; }
    if ((form.mobile_number.match(/\d/g) || []).length < 10) { setError('Mobile number must contain at least 10 digits.'); return; }
    if (!form.follow_up_date || new Date(form.follow_up_date) <= new Date()) { setError('Follow-up date must be in the future.'); return; }
    try {
      const payload = { ...form, assigned_executive_id: editingLead && form.assigned_executive_id ? Number(form.assigned_executive_id) : null, expected_revenue: Number(form.expected_revenue || 0), follow_up_date: form.follow_up_date || null, email: form.email || null, mobile_number: form.mobile_number || null, allow_duplicate_mobile: allowDuplicateMobile };
      if (editingLead && String(editingLead.assigned_executive_id || '') !== String(form.assigned_executive_id || '')) {
        await axios.post(`${API}/${editingLead.id}/assign`, { executive_id: form.assigned_executive_id ? Number(form.assigned_executive_id) : null }, config());
      }
      const { data } = editingLead ? await axios.patch(`${API}/${editingLead.id}`, payload, config()) : await axios.post(API, payload, config());
      setMessage(editingLead ? `${data.lead_id} updated successfully.` : `${data.lead_id} created and assigned to ${data.assigned_executive}.`); setForm(initialForm); setEditingLead(null); setShowForm(false); load();
    } catch (requestError) {
      const detail = requestError.response?.data?.detail;
      if (detail?.code === 'DUPLICATE_MOBILE' && window.confirm(`${detail.message} (${detail.lead_id}). Save anyway?`)) return save(null, true);
      const validationMessage = Array.isArray(detail) ? detail.map((item) => item.msg.replace(/^Value error, /, '')).join(' · ') : null;
      setError(typeof detail === 'string' ? detail : validationMessage || detail?.message || 'Unable to create lead.');
    }
  };

  const openCreate = () => { setEditingLead(null); setForm(initialForm); setDuplicates(null); setShowForm(true); };
  const openEdit = (lead) => {
    const localFollowUp = lead.follow_up_date ? new Date(new Date(lead.follow_up_date).getTime() - new Date(lead.follow_up_date).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : '';
    setEditingLead(lead); setDuplicates(null); setForm({ company_name: lead.company_name, contact_person: lead.contact_person || '', email: lead.email || '', mobile_number: lead.mobile_number || '', country: lead.country || '', city: lead.city || '', industry: lead.industry || '', lead_source: lead.lead_source || 'Website', assigned_executive_id: lead.assigned_executive_id || '', priority: lead.priority, status: lead.status, expected_revenue: lead.expected_revenue, follow_up_date: localFollowUp, notes: lead.notes || '', exhibition: lead.exhibition || '' }); setShowForm(true);
  };

  const remove = async (lead) => {
    if (!window.confirm(`Delete ${lead.lead_id}? This cannot be undone.`)) return;
    try { await axios.delete(`${API}/${lead.id}`, config()); setMessage(`${lead.lead_id} deleted.`); load(); }
    catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to delete lead.'); }
  };

  const openActivities = (lead) => setActivityLead(lead);
  const exportExcel = async () => { const response = await axios.get(`${API}/export/xlsx`, { ...config(), responseType: 'blob' }); const url = URL.createObjectURL(response.data); const link = document.createElement('a'); link.href = url; link.download = `my-leads-${new Date().toISOString().slice(0,10)}.xlsx`; link.click(); URL.revokeObjectURL(url); };
  const importExcel = async (event) => { const [file] = event.target.files; event.target.value=''; if(!file)return; const body=new FormData(); body.append('file',file); setImportErrors([]); try{const {data}=await axios.post(`${API}/import/xlsx`,body,config());setMessage(`${data.imported} leads imported${data.failed?` · ${data.failed} rows failed`:''}.`);setImportErrors(data.errors||[]);load();}catch(requestError){setError(requestError.response?.data?.detail||'Unable to import workbook.');} };
  const uploadForLead = async (event, lead) => { const [file]=event.target.files; event.target.value=''; if(!file)return; const body=new FormData();body.append('attachment',file);try{await axios.post(`${API}/${lead.id}/attachments`,body,config());setMessage(`${file.name} attached to ${lead.lead_id}.`);}catch(requestError){setError(requestError.response?.data?.detail||'Unable to upload attachment.');} };

  const archive = async (lead) => {
    await axios.post(`${API}/${lead.id}/${lead.is_archived ? 'restore' : 'archive'}`, {}, config()); load();
  };

  return <AssignmentContext.Provider value={{ executives, value: form.assigned_executive_id, setValue: (value) => setForm({ ...form, assigned_executive_id: value }), form, setForm, locationApi }}><section className="lead-module">
    <div className="lead-top"><div><p>LEAD MANAGEMENT</p><h2>My assigned leads</h2></div><div className="lead-top-actions"><label className="import-button"><FileSpreadsheet size={17}/> Import Excel<input type="file" accept=".xlsx" onChange={importExcel}/></label><button className="export-button" onClick={exportExcel}><Download size={17}/> Export Excel</button><button onClick={openCreate}><Plus size={17} /> Create lead</button></div></div>
    {reminders.length > 0 && <button className="reminder-strip" onClick={() => setShowReminders(true)}><CalendarClock size={19} /><strong>{reminders.filter((item) => item.overdue).length} overdue</strong><span>{reminders.length} open follow-up reminders</span><small>View reminders →</small></button>}
    {message && <div className="lead-message success">{message}</div>}{error && <div className="lead-message error">{error}</div>}{importErrors.length>0&&<div className="import-errors"><strong>Rows that need attention</strong>{importErrors.map((item)=><p key={`${item.row}-${String(item.error)}`}>Row {item.row}: {typeof item.error==='string'?item.error:JSON.stringify(item.error)}</p>)}</div>}
    <div className="lead-filters"><label className="lead-search"><Search size={16} /><input placeholder="Search lead ID, company, contact, email or mobile" value={filters.search} onChange={(event) => setFilters({ ...filters, search: event.target.value })} /></label><select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}><option value="">All statuses</option>{filterStatuses.map((item) => <option key={item}>{item}</option>)}</select><select value={filters.source} onChange={(event) => setFilters({ ...filters, source: event.target.value })}><option value="">All sources</option>{sources.map((item) => <option key={item}>{item}</option>)}</select><select value={filters.priority} onChange={(event) => setFilters({ ...filters, priority: event.target.value })}><option value="">All priorities</option>{priorities.map((item) => <option key={item}>{item}</option>)}</select><label className="archive-toggle"><input type="checkbox" checked={filters.archived} onChange={(event) => setFilters({ ...filters, archived: event.target.checked })} /> Archived</label></div>
    <LeadTable leads={leads} loading={loading} openEdit={openEdit} openActivities={openActivities} uploadForLead={uploadForLead} archive={archive} remove={remove} />
    {showForm && <div className="lead-modal" role="dialog" aria-modal="true"><form onSubmit={save}><div className="form-head"><div><h3>{editingLead?'Edit lead':'Create a new lead'}</h3><p><UserRoundCheck size={15} /> Assigned to {user.name}</p><small>All fields are required</small></div><button type="button" onClick={() => setShowForm(false)}><X size={20} /></button></div>{duplicates?.duplicate_email&&<div className="duplicate-warning">Duplicate email detected{duplicates.email_lead_id?` in ${duplicates.email_lead_id}`:''}. Saving will be blocked.</div>}{duplicates?.duplicate_mobile&&<div className="duplicate-warning">Duplicate mobile detected{duplicates.mobile_lead_id?` in ${duplicates.mobile_lead_id}`:''}. You can confirm the warning when saving.</div>}<div className="lead-form-grid"><Field label="Company name *"><input required value={form.company_name} onChange={(e) => setForm({ ...form, company_name: e.target.value })} /></Field><Field label="Contact person *"><input required value={form.contact_person} onChange={(e) => setForm({ ...form, contact_person: e.target.value })} /></Field><Field label="Email *"><input required type="email" placeholder="name@company.com" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field><Field label="Mobile number *"><input required type="tel" minLength="10" placeholder="At least 10 digits" value={form.mobile_number} onChange={(e) => setForm({ ...form, mobile_number: e.target.value })} /></Field><Field label="Country *"><input required value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} /></Field><Field label="City *"><input required value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} /></Field><Field label="Industry *"><input required value={form.industry} onChange={(e) => setForm({ ...form, industry: e.target.value })} /></Field><Field label="Lead source *"><select required value={form.lead_source} onChange={(e) => setForm({ ...form, lead_source: e.target.value })}>{sources.map((item) => <option key={item}>{item}</option>)}</select></Field>{editingLead&&<Field label="Assigned Executive *"><input value={user.name} disabled /></Field>}<Field label="Priority *"><select required value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>{priorities.map((item) => <option key={item}>{item}</option>)}</select></Field><Field label="Status *"><select required value={form.status} disabled={!editingLead} onChange={(e) => setForm({ ...form, status: e.target.value })}>{editingLead?<><option value={editingLead.status}>{editingLead.status}</option>{(nextStatuses[editingLead.status]||[]).map((item)=><option key={item}>{item}</option>)}</>:<option>New</option>}</select></Field><Field label="Expected revenue *"><input required type="number" min="0" step="0.01" value={form.expected_revenue} onChange={(e) => setForm({ ...form, expected_revenue: e.target.value })} /></Field><Field label="Follow-up date *"><input required type="datetime-local" min={minimumFollowUp()} value={form.follow_up_date} onChange={(e) => setForm({ ...form, follow_up_date: e.target.value })} /></Field><Field label="Exhibition *"><input required value={form.exhibition} onChange={(e) => setForm({ ...form, exhibition: e.target.value })} /></Field><Field label="Notes *" wide><textarea required rows="3" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field></div><div className="form-actions"><button type="button" onClick={() => setShowForm(false)}>Cancel</button><button type="submit">{editingLead?'Save changes':'Create lead'}</button></div></form></div>}
    {activityLead&&<LeadWorkflow lead={activityLead} executives={executives} config={config} onClose={()=>setActivityLead(null)} onUpdated={load}/>} 
    {showReminders&&<div className="lead-modal" role="dialog" aria-modal="true"><section className="reminder-panel"><div className="form-head"><div><h3>Follow-up reminders</h3><p>Every follow-up is logged in lead history and the audit trail.</p></div><button onClick={()=>setShowReminders(false)}><X size={20}/></button></div><div className="reminder-list">{reminders.map((item)=><article key={item.id} className={item.overdue?'overdue':''}><CalendarClock size={17}/><div><strong>{item.company_name}</strong><p>{item.notes||'No follow-up notes provided.'}</p><time>{new Date(item.due_at).toLocaleString()}</time></div><span>{item.overdue?'Overdue':'Upcoming'}</span></article>)}</div></section></div>}
  </section></AssignmentContext.Provider>;
}

function Field({ label, wide, children }) {
  const assignment = useContext(AssignmentContext);
  if (label === 'Exhibition *') return null;
  if (label === 'Country *') {
    const countries = assignment.locationApi?.Country?.getAllCountries?.() || [];
    return <label><span>{label}</span><select required value={assignment.form.country} onChange={(event)=>assignment.setForm({...assignment.form,country:event.target.value,city:''})}><option value="">Select country</option>{countries.map((item)=><option key={item.isoCode} value={item.name}>{item.name}</option>)}</select></label>;
  }
  if (label === 'City *') {
    const countries = assignment.locationApi?.Country?.getAllCountries?.() || [];
    const country = countries.find((item)=>item.name===assignment.form.country);
    const states = country ? assignment.locationApi.State.getStatesOfCountry(country.isoCode) : [];
    const cities = country ? [...new Set((states.length ? states.flatMap((state)=>assignment.locationApi.City.getCitiesOfState(country.isoCode,state.isoCode)) : assignment.locationApi.City.getCitiesOfCountry(country.isoCode)).map((city)=>city.name))].sort() : [];
    return <label><span>{label}</span><select required disabled={!country} value={assignment.form.city} onChange={(event)=>assignment.setForm({...assignment.form,city:event.target.value})}><option value="">{country?'Select city':'Select country first'}</option>{cities.map((city)=><option key={city}>{city}</option>)}</select></label>;
  }
  if (label === 'Assigned Executive *') return <label><span>{label}</span><select value={assignment.value} onChange={(event) => assignment.setValue(event.target.value)}><option value="">Not assigned</option>{assignment.executives.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>;
  return <label className={wide ? 'wide' : ''}><span>{label}</span>{children}</label>;
}

function LeadTable({ leads, loading, openEdit, openActivities, uploadForLead, archive, remove }) {
  return <div className="lead-table-wrap"><table className="lead-table">
    <thead><tr><th>Lead</th><th>Contact</th><th>Source</th><th>Assigned to</th><th>Priority</th><th>Status</th><th>Expected revenue</th><th>Follow-up</th><th>Actions</th></tr></thead>
    <tbody>{leads.map((lead) => <tr key={lead.id}>
      <td><strong>{lead.company_name}</strong><small>{lead.lead_id}</small></td>
      <td><span>{lead.contact_person || '—'}</span><small>{lead.email || lead.mobile_number || 'No contact details'}</small></td>
      <td>{lead.lead_source || '—'}</td>
      <td><span className={`assignee-pill ${lead.assigned_executive ? '' : 'unassigned'}`}>{lead.assigned_executive || 'Not assigned'}</span></td>
      <td><span className={`priority ${lead.priority.toLowerCase()}`}>{lead.priority}</span></td>
      <td><span className={`status-pill ${lead.status.toLowerCase().replaceAll(' ','-')}`}>{lead.status}</span></td>
      <td>{money.format(lead.expected_revenue)}</td>
      <td>{lead.follow_up_date ? new Date(lead.follow_up_date).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—'}</td>
      <td><div className="row-actions"><button className="icon-action" title="Edit" onClick={() => openEdit(lead)}><Edit3 size={15}/></button><button className="icon-action" title="Workflow" onClick={() => openActivities(lead)}><Activity size={15}/></button><label className="icon-action attachment-action" title="Upload attachment"><Paperclip size={15}/><input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp,.docx,.xlsx" onChange={(event) => uploadForLead(event, lead)}/></label><button className="icon-action" title={lead.is_archived ? 'Restore' : 'Archive'} onClick={() => archive(lead)}><Archive size={15}/></button><button className="icon-action danger" title="Delete" onClick={() => remove(lead)}><Trash2 size={15}/></button></div></td>
    </tr>)}{!leads.length && <tr><td colSpan="9" className="empty-leads">{loading ? 'Loading leads…' : 'No leads match this view.'}</td></tr>}</tbody>
  </table></div>;
}
