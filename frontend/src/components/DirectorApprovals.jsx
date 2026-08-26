import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import './DirectorApprovals.css';

const headers = () => ({ Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` });

export default function DirectorApprovals() {
  const [quotes, setQuotes] = useState([]);
  const [designs, setDesigns] = useState([]);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    setError('');
    try {
      const [quoteResponse, designResponse] = await Promise.all([
        axios.get('http://localhost:8000/api/quotations', { headers: headers(), params: { status_filter: 'Pending Approval', _t: Date.now() } }),
        axios.get('http://localhost:8000/api/designs', { headers: headers(), params: { _t: Date.now() } }),
      ]);
      setQuotes(quoteResponse.data);
      setDesigns(designResponse.data.filter(item => ['Client Review', 'Client Approval'].includes(item.status)));
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to load approvals.');
    }
  }, []);
  useEffect(() => { const initial = window.setTimeout(load, 0); const timer = window.setInterval(load, 3000); return () => { window.clearTimeout(initial); window.clearInterval(timer); }; }, [load]);
  return <section className="director-approvals part4-page">
    <div className="part4-heading"><div><h2>Approvals</h2></div><button onClick={() => load()}>Refresh now</button></div>
    {error && <p className="part4-error">{error}</p>}
    <div className="part4-section"><h3>Quotation approvals</h3><div className="approval-list">{quotes.map(item => <article className="approval-record" key={item.id}><h4>{item.quote_number}</h4><dl><div><dt>Company name</dt><dd>{item.company_name||item.client}</dd></div><div><dt>Status</dt><dd>{item.status}</dd></div><div><dt>Approval for</dt><dd>{item.client_type} quotation</dd></div><div><dt>Sales executive</dt><dd>{item.sales_executive||'Not assigned'}</dd></div><div><dt>Total</dt><dd>{new Intl.NumberFormat('en-IN',{style:'currency',currency:item.currency||'INR'}).format(item.total_amount||0)}</dd></div></dl></article>)}{!quotes.length && <p>No quotation approvals are pending.</p>}</div></div>
    <div className="part4-section"><h3>Design approvals</h3><div className="approval-list">{designs.map(item => <article className="approval-record" key={item.id}><h4>{item.request_id}</h4><dl><div><dt>Company name</dt><dd>{item.company_name}</dd></div><div><dt>Status</dt><dd>{item.status}</dd></div><div><dt>Approval for</dt><dd>Design Client review</dd></div><div><dt>Lead reference</dt><dd>{item.lead_code||'Direct client'}</dd></div><div><dt>Designer</dt><dd>{item.assigned_designer||'Not assigned'}</dd></div></dl></article>)}{!designs.length && <p>No design approvals are pending.</p>}</div></div>
  </section>;
}
