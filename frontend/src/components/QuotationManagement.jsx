import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { CheckCircle2, Copy, Download, FilePlus2, Printer, Send, Trash2, Upload, X, XCircle } from 'lucide-react';
import './QuotationManagement.css';
import './QuotationSplit.css';

const API = 'http://localhost:8000/api/quotations';
const dateValue = (days = 0) => new Date(Date.now() + days * 86400000).toISOString().slice(0, 10);
const boothLine = { service: 'Booth Rental', description: '', quantity: 1, unit: 'Sq. m.', unit_price: 0, discount: 0, gst_rate: 18 };
const designLine = { service: 'Graphics + Logo', description: '', quantity: 1, unit: 'Unit', unit_price: 0, discount: 0, gst_rate: 18 };
const blank = (type = 'Booth Client') => ({ client_id: '', design_request_id: '', exhibition_id: '', booth_id: '', booth_details: '', manpower_details: '', transportation_details: '', issue_date: dateValue(), expiry_date: dateValue(7), currency: 'INR', discount: 0, notes: '', line_items: [{ ...(type === 'Design Client' ? designLine : boothLine) }] });
const money = (value, currency = 'INR') => new Intl.NumberFormat('en-IN', { style: 'currency', currency }).format(value || 0);
const statuses = ['Draft', 'Pending Approval', 'Approved', 'Sent', 'Negotiation', 'Accepted', 'Rejected', 'Expired', 'Converted'];

export default function QuotationManagement({ user }) {
  const manager = user.role === 'Sales Manager' || user.role === 'Administrator';
  const [quotes, setQuotes] = useState([]);
  const [options, setOptions] = useState({ clients: [], design_requests: [], exhibitions: [], booths: [], services: [], design_services: [] });
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState(null);
  const [form, setForm] = useState(blank());
  const [formType, setFormType] = useState('Booth Client');
  const [designFile, setDesignFile] = useState(null);
  const [editing, setEditing] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [negotiating, setNegotiating] = useState(null);
  const [negotiation, setNegotiation] = useState({ summary: '', agreed_terms: '', next_follow_up: '' });
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const config = useCallback(() => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` } }), []);

  const load = useCallback(async () => {
    try {
      const [list, opts] = await Promise.all([
        axios.get(API, { ...config(), params: { status_filter: filter || undefined } }),
        axios.get(`${API}/options`, config()),
      ]);
      setQuotes(list.data); setOptions(opts.data); setError('');
    } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to load quotations.'); }
  }, [config, filter]);

  useEffect(() => { const first = setTimeout(load, 100); const timer = setInterval(load, 3000); return () => { clearTimeout(first); clearInterval(timer); }; }, [load]);

  const open = async (quote) => setSelected((await axios.get(`${API}/${quote.id}`, config())).data);
  const create = (type) => { setEditing(null); setFormType(type); setForm(blank(type)); setDesignFile(null); setError(''); setShowForm(true); };
  const edit = async (quote) => {
    const data = (await axios.get(`${API}/${quote.id}`, config())).data;
    setEditing(quote); setFormType(data.client_type); setDesignFile(null);
    setForm({ client_id: data.client_id, design_request_id: data.design_request_id || '', exhibition_id: data.exhibition_id || '', booth_id: data.booth_id || '', booth_details: data.booth_details || '', manpower_details: data.manpower_details || '', transportation_details: data.transportation_details || '', issue_date: data.issue_date, expiry_date: data.expiry_date, currency: data.currency, discount: data.discount, notes: data.notes || '', line_items: data.line_items });
    setShowForm(true);
  };

  const save = async (event) => {
    event.preventDefault(); setError('');
    try {
      const payload = { ...form, client_id: Number(form.client_id), design_request_id: form.design_request_id ? Number(form.design_request_id) : null, exhibition_id: form.exhibition_id ? Number(form.exhibition_id) : null, booth_id: form.booth_id ? Number(form.booth_id) : null, discount: Number(form.discount), line_items: form.line_items.map((item) => ({ ...item, quantity: Number(item.quantity), unit_price: Number(item.unit_price), discount: Number(item.discount), gst_rate: Number(item.gst_rate) })) };
      const response = editing ? await axios.patch(`${API}/${editing.id}`, payload, config()) : await axios.post(API, payload, config());
      if (formType === 'Design Client' && designFile) {
        const body = new FormData(); body.append('attachment', designFile);
        await axios.post(`${API}/${response.data.id}/attachments`, body, config());
      }
      setMessage(`${response.data.quote_number} saved in ${formType === 'Design Client' ? 'Design' : 'Booth'} Quotations.`); setShowForm(false); setDesignFile(null); load();
    } catch (requestError) {
      const detail = requestError.response?.data?.detail;
      setError(Array.isArray(detail) ? detail.map((item) => item.msg).join(' · ') : detail || 'Unable to save quotation.');
    }
  };

  const action = async (quote, name, body = {}) => { try { const { data } = await axios.post(`${API}/${quote.id}/${name}`, body, config()); setMessage(`${data.quote_number}: ${data.status}.`); setSelected(null); load(); } catch (requestError) { setError(requestError.response?.data?.detail || `Unable to ${name} quotation.`); } };
  const startNegotiation = (quote) => { setNegotiating(quote); setNegotiation({ summary: '', agreed_terms: '', next_follow_up: '' }); setError(''); };
  const saveNegotiation = async (event) => {
    event.preventDefault(); setError('');
    try {
      const payload = { ...negotiation, next_follow_up: negotiation.next_follow_up || null };
      const { data } = await axios.post(`${API}/${negotiating.id}/negotiate`, payload, config());
      setMessage(`${data.quote_number} entered Negotiation. The client can accept it from the secure quotation email link.`);
      setNegotiating(null); await load();
    } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to save negotiation details.'); }
  };
  const remove = async (quote) => { if (!window.confirm(`Delete ${quote.quote_number}?`)) return; try { await axios.delete(`${API}/${quote.id}`, config()); load(); } catch (requestError) { setError(requestError.response?.data?.detail || 'Unable to delete quotation.'); } };
  const pdf = async (quote, print = false) => { const { data } = await axios.get(`${API}/${quote.id}/${print ? 'print' : 'pdf'}`, { ...config(), responseType: 'blob' }); const url = URL.createObjectURL(data); if (print) window.open(url, '_blank'); else { const link = document.createElement('a'); link.href = url; link.download = `${quote.quote_number}.pdf`; link.click(); } setTimeout(() => URL.revokeObjectURL(url), 30000); };
  const openAttachment = async (quote, attachment) => { const { data } = await axios.get(`${API}/${quote.id}/attachments/${attachment.id}`, { ...config(), responseType: 'blob' }); const url = URL.createObjectURL(data); window.open(url, '_blank'); setTimeout(() => URL.revokeObjectURL(url), 30000); };
  const send = (quote) => action(quote, 'send', { subject: `Quotation ${quote.quote_number}`, message: 'Please find your quotation attached.' });
  const updateLine = (index, key, value) => setForm((current) => ({ ...current, line_items: current.line_items.map((line, lineIndex) => lineIndex === index ? { ...line, [key]: value } : line) }));
  const total = form.line_items.reduce((sum, line) => { const base = Number(line.quantity) * Number(line.unit_price); const net = Math.max(0, base - Number(line.discount)); return sum + net + net * Number(line.gst_rate) / 100; }, 0) - Number(form.discount);
  const selectedDesignRequest = options.design_requests.find((item) => item.id === Number(form.design_request_id));
  const boothQuotes = quotes.filter((quote) => quote.client_type === 'Booth Client');
  const designQuotes = quotes.filter((quote) => quote.client_type === 'Design Client' && quote.design_request_id);

  const chooseClient = (value) => {
    setForm((current) => ({ ...current, client_id: value, design_request_id: '', booth_id: '' }));
  };
  const chooseDesignRequest = (value) => {
    const request = options.design_requests.find((item) => item.id === Number(value));
    setForm((current) => ({ ...current, design_request_id: value, client_id: request?.client_id || '', exhibition_id: '', booth_id: '' }));
  };

  const renderTable = (rows, type) => <div className="quote-table"><table><thead><tr><th>Quotation No.</th><th>Company / Client</th><th>{type === 'Design Client' ? 'Approved Design / Lead' : 'Exhibition / Booth'}</th><th>Issue / Expiry</th><th>Total</th><th>Status</th><th>Actions</th></tr></thead><tbody>{rows.length === 0 ? <tr><td colSpan="7" className="quote-empty">No {type === 'Design Client' ? 'design' : 'booth'} quotations found.</td></tr> : rows.map((quote) => <tr key={quote.id}><td><strong>{quote.quote_number}</strong><small>Revision {quote.revision_number}</small></td><td><strong>{quote.company_name || quote.client}</strong><small>{quote.client && quote.client !== '—' ? `${quote.client} · ` : ''}{quote.client_code || quote.sales_executive}</small></td><td>{type === 'Design Client' ? (quote.originating_lead_id || 'Design Lead') : (quote.exhibition || '—')}<small>{type === 'Design Client' ? (quote.design_request_code || quote.booth_details || 'Approved design') : `Booth ${quote.booth || '—'}`}</small></td><td>{quote.issue_date || '—'}<small>Expires {quote.expiry_date || '—'}</small></td><td>{money(quote.total_amount, quote.currency)}</td><td><span className={`q-status ${quote.status.toLowerCase().replaceAll(' ', '-')}`}>{quote.status}</span></td><td><div className="quote-actions"><button onClick={() => open(quote)}>View</button>{!manager && ['Draft', 'Rejected'].includes(quote.status) && <button onClick={() => edit(quote)}>Edit</button>}{!manager && quote.status === 'Draft' && <><button onClick={() => action(quote, 'submit')}>Submit</button><button onClick={() => remove(quote)}><Trash2 size={14} /></button></>}{manager && quote.status === 'Pending Approval' && <><button onClick={() => action(quote, 'approve', { comments: 'Approved' })}><CheckCircle2 size={14} /></button><button onClick={() => { const comments = window.prompt('Rejection reason:'); if (comments) action(quote, 'reject', { comments }); }}><XCircle size={14} /></button></>}{!manager && quote.status === 'Approved' && <button onClick={() => send(quote)}><Send size={14} /></button>}{!manager && quote.status === 'Sent' && <button onClick={() => startNegotiation(quote)}>Record negotiation</button>}{!manager && quote.status === 'Negotiation' && <button onClick={() => open(quote)}>Negotiation details</button>}<button onClick={() => pdf(quote)}><Download size={14} /></button><button onClick={() => pdf(quote, true)}><Printer size={14} /></button>{!manager && <button onClick={() => action(quote, 'duplicate')}><Copy size={14} /></button>}</div></td></tr>)}</tbody></table></div>;

  return <section className="quote-module">
    <div className="quote-title"><div><p>QUOTATION MANAGEMENT</p><h2>{manager ? 'Team quotations' : 'My quotations'}</h2></div></div>
    {message && <div className="quote-alert success">{message}</div>}{error && <div className="quote-alert error">{String(error)}</div>}
    <div className="quote-filter"><select value={filter} onChange={(event) => setFilter(event.target.value)}><option value="">All statuses</option>{statuses.map((item) => <option key={item}>{item}</option>)}</select></div>
    <section className="quote-group"><div className="quote-group-head"><div><h3>Booth Quotations</h3><p>Reserved Booth Client quotations and booking workflow.</p></div>{!manager && <button onClick={() => create('Booth Client')}><FilePlus2 size={16} /> Create Quotation</button>}</div>{renderTable(boothQuotes, 'Booth Client')}</section>
    <section className="quote-group design"><div className="quote-group-head"><div><h3>Design Quotations</h3><p>Quotations linked to client-approved designs and originating leads.</p></div>{!manager && <button onClick={() => create('Design Client')}><FilePlus2 size={16} /> Create Design Quotation</button>}</div>{renderTable(designQuotes, 'Design Client')}</section>

    {negotiating && <div className="quote-modal"><form className="negotiation-form" onSubmit={saveNegotiation}><header><div><small>NEGOTIATION · {negotiating.quote_number}</small><h3>{negotiating.company_name || negotiating.client}</h3><p>{negotiating.client_code || 'Client'} · Total {money(negotiating.total_amount, negotiating.currency)}</p></div><button type="button" onClick={() => setNegotiating(null)}><X /></button></header>{error && <div className="quote-alert error">{String(error)}</div>}<label>Discussion summary *<textarea required minLength="3" value={negotiation.summary} onChange={(event) => setNegotiation({ ...negotiation, summary: event.target.value })} placeholder="Record what was discussed with the client, objections, pricing points and next action." /></label><label>Agreed terms / proposed changes<textarea value={negotiation.agreed_terms} onChange={(event) => setNegotiation({ ...negotiation, agreed_terms: event.target.value })} placeholder="Record agreed scope, commercial terms or changes." /></label><label>Next follow-up<input type="datetime-local" value={negotiation.next_follow_up} onChange={(event) => setNegotiation({ ...negotiation, next_follow_up: event.target.value })} /></label><div className="negotiation-note">Saving moves the quotation to Negotiation. Client Acceptance still happens through the secure link in the quotation email; acceptance then generates the invoice automatically.</div><footer><button type="button" onClick={() => setNegotiating(null)}>Cancel</button><button>Save negotiation</button></footer></form></div>}

    {showForm && <div className="quote-modal"><form className="quote-form" onSubmit={save}><header><div><h3>{editing ? `Edit ${formType === 'Design Client' ? 'Design' : 'Booth'} Quotation` : formType === 'Design Client' ? 'Create Design Quotation' : 'Create Booth Quotation'}</h3><p>{formType === 'Design Client' ? 'Only approved Design Clients are available.' : 'Uses the existing reserved-booth workflow.'}</p></div><button type="button" onClick={() => setShowForm(false)}><X /></button></header>
      <div className="quote-fields">{formType === 'Design Client' ? <><label>Approved Design Lead *<select required value={form.design_request_id} onChange={(event) => chooseDesignRequest(event.target.value)}><option value="">Select approved design lead</option>{options.design_requests.map((item) => <option key={item.id} value={item.id}>{item.company_name} · {item.lead_id} · {item.code}</option>)}</select></label><label>Company Name<input readOnly value={selectedDesignRequest?.company_name || ''} /></label><label>Design details<textarea value={form.booth_details} onChange={(event) => setForm({ ...form, booth_details: event.target.value })} placeholder="Design dimensions and requirements" /></label></> : <><label>Client / Company Name *<select required value={form.client_id} onChange={(event) => chooseClient(event.target.value)}><option value="">Select Booth Client</option>{options.clients.filter((item) => item.client_type === 'Booth Client').map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Exhibition<select value={form.exhibition_id} onChange={(event) => setForm({ ...form, exhibition_id: event.target.value, booth_id: '' })}><option value="">Select exhibition</option>{options.exhibitions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Reserved booth *<select required value={form.booth_id} onChange={(event) => { const booth = options.booths.find((item) => item.id === Number(event.target.value)); setForm({ ...form, booth_id: event.target.value, booth_details: booth ? `Booth ${booth.number} · Hall ${booth.hall_number} · ${booth.width} × ${booth.length} m` : '' }); }}><option value="">Select booth</option>{options.booths.filter((item) => item.client_id === Number(form.client_id) && (!form.exhibition_id || item.exhibition_id === Number(form.exhibition_id))).map((item) => <option key={item.id} value={item.id}>{item.number} · Hall {item.hall_number}</option>)}</select></label></>}<label>Issue date *<input required type="date" value={form.issue_date} onChange={(event) => setForm({ ...form, issue_date: event.target.value })} /></label><label>Expiry date *<input required type="date" min={form.issue_date} value={form.expiry_date} onChange={(event) => setForm({ ...form, expiry_date: event.target.value })} /></label><label>Currency<select value={form.currency} onChange={(event) => setForm({ ...form, currency: event.target.value })}><option>INR</option><option>USD</option><option>EUR</option></select></label></div>
      {formType === 'Design Client' && <><div className="quote-fields"><label>Manpower details<textarea value={form.manpower_details} onChange={(event) => setForm({ ...form, manpower_details: event.target.value })} placeholder="Roles, headcount, shifts or duration" /></label><label>Transportation details<textarea value={form.transportation_details} onChange={(event) => setForm({ ...form, transportation_details: event.target.value })} placeholder="Vehicle, route, handling or delivery requirements" /></label></div><div className="quote-design-upload"><label><Upload size={17} /> Approved design attachment<input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" onChange={(event) => setDesignFile(event.target.files[0] || null)} /></label><span>{designFile?.name || selectedDesignRequest?.code || 'Attach the approved design file'}</span></div></>}
      <div className="quote-lines"><h4>{formType === 'Design Client' ? 'Design rental items and services' : 'Services and items'}</h4>{form.line_items.map((line, index) => <div className="quote-line" key={index}><select value={line.service} onChange={(event) => updateLine(index, 'service', event.target.value)}>{(formType === 'Design Client' ? options.design_services : options.services).map((item) => <option key={item}>{item}</option>)}</select>{['description', 'quantity', 'unit', 'unit_price', 'discount', 'gst_rate'].map((key) => <input key={key} required={key === 'description' && line.service === 'Others'} type={['quantity', 'unit_price', 'discount', 'gst_rate'].includes(key) ? 'number' : 'text'} min="0" step="0.01" placeholder={key === 'description' && line.service === 'Others' ? 'Custom service / item *' : key.replaceAll('_', ' ')} value={line[key]} onChange={(event) => updateLine(index, key, event.target.value)} />)}<button type="button" disabled={form.line_items.length === 1} onClick={() => setForm({ ...form, line_items: form.line_items.filter((_item, lineIndex) => lineIndex !== index) })}><X size={14} /></button></div>)}<button type="button" className="add-line" onClick={() => setForm({ ...form, line_items: [...form.line_items, { ...(formType === 'Design Client' ? designLine : boothLine) }] })}>+ Add service</button></div>
      <div className="quote-bottom"><label>Quotation discount<input type="number" min="0" value={form.discount} onChange={(event) => setForm({ ...form, discount: event.target.value })} /></label><label>Notes<textarea value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} /></label><strong>Total Price / Final Net Amount: {money(total, form.currency)}</strong></div><footer><button type="button" onClick={() => setShowForm(false)}>Cancel</button><button>Save {formType === 'Design Client' ? 'Design ' : ''}Quotation</button></footer></form></div>}

    {selected && <div className="quote-modal"><div className="quote-detail"><header><div><h3>Quotation No. {selected.quote_number}</h3><p><strong>{selected.company_name}</strong> · {selected.client_type} · {selected.status} · Revision {selected.revision_number}</p></div><button onClick={() => setSelected(null)}><X /></button></header><div className="quote-summary">{[['Company Name', selected.company_name], ['Client', selected.client], ['Client ID', selected.client_code], ['Sales Executive', selected.sales_executive], ['Exhibition', selected.client_type === 'Design Client' ? 'Not applicable — Design Client' : selected.exhibition], ...(selected.client_type === 'Design Client' ? [['Design Lead', selected.originating_lead_id], ['Approved Design', selected.design_request_code], ['Design details', selected.booth_details]] : [['Booth', selected.booth], ['Booth details', selected.booth_details || selected.booth]]), ['Issue Date', selected.issue_date], ['Expiry Date', selected.expiry_date], ['Subtotal', money(selected.subtotal, selected.currency)], ['GST / Tax', money(selected.gst_amount, selected.currency)], ['Discount', money(selected.discount, selected.currency)], ['Total / Net Amount', money(selected.total_amount, selected.currency)], ['Invoice', selected.invoice_number], ['Invoice Status', selected.invoice_status], ['Payment Balance', selected.invoice_number ? money(selected.invoice_balance, selected.currency) : 'Not generated'], ['Client Stage', selected.client_stage]].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value || '—'}</strong></div>)}</div>{selected.manpower_details && <section><h4>Manpower</h4><p>{selected.manpower_details}</p></section>}{selected.transportation_details && <section><h4>Transportation</h4><p>{selected.transportation_details}</p></section>}{selected.notes && <section><h4>Notes</h4><p>{selected.notes}</p></section>}<section><h4>Line items</h4>{selected.line_items?.map((item) => <div className="quote-detail-line" key={item.id}><strong>{item.service}{item.description ? ` · ${item.description}` : ''}</strong><span>{item.quantity} {item.unit} × {money(item.unit_price, selected.currency)}</span><b>{money(item.line_total, selected.currency)}</b></div>)}</section>{selected.attachments?.length > 0 && <section><h4>Booth picture / design</h4>{selected.attachments.map((item) => <button className="quote-attachment" key={item.id} onClick={() => openAttachment(selected, item)}>{item.name}</button>)}</section>}<section><h4>Status history</h4>{selected.history?.map((item, index) => <p key={index}><strong>{item.status}</strong> · {item.actor} · {new Date(`${item.created_at}Z`).toLocaleString()} {item.comments && `· ${item.comments}`}</p>)}</section><section><h4>Revision history</h4>{selected.revisions?.map((item) => <p key={item.revision_number}>Revision {item.revision_number} saved {new Date(`${item.created_at}Z`).toLocaleString()}</p>)}</section></div></div>}
  </section>;
}
