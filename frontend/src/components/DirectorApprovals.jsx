import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';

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
  useEffect(() => { const initial = window.setTimeout(load, 0); const timer = window.setInterval(load, 300000); return () => { window.clearTimeout(initial); window.clearInterval(timer); }; }, [load]);
  return <section className="director-approvals part4-page">
    <div className="part4-heading"><div><h2>Approvals</h2></div><button onClick={() => load()}>Refresh now</button></div>
    {error && <p className="part4-error">{error}</p>}
    <div className="part4-section"><h3>Quotation approvals</h3><div className="part4-grid">{quotes.map(item => <article className="part4-card" key={item.id}><span>{item.quote_number}</span><strong>{item.client}</strong><small>{item.status} · {item.sales_executive}</small></article>)}{!quotes.length && <p>No quotation approvals are pending.</p>}</div></div>
    <div className="part4-section"><h3>Design approvals</h3><div className="part4-grid">{designs.map(item => <article className="part4-card" key={item.id}><span>{item.request_id}</span><strong>{item.company_name}</strong><small>{item.status} · Booth {item.booth_number}</small></article>)}{!designs.length && <p>No design approvals are pending.</p>}</div></div>
  </section>;
}
