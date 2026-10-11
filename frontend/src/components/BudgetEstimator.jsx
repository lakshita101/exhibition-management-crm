import { useEffect, useState } from 'react';
import { Calculator, FileUp, Save, Sparkles } from 'lucide-react';
import axios from 'axios';
import './BudgetEstimator.css';

const API = '/api/budget-estimates';
const METRO_CITIES = ['Delhi', 'Mumbai', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata', 'Pune', 'Ahmedabad'];
const blank = {
  exhibition_id: '', event_name: '', city: 'Delhi', venue: '', stall_size_sqm: '18',
  open_sides: '3', event_start_date: '', event_end_date: '',
  installation_deadline: '', client_budget: '',
};
const rupees = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const uploadCategories = ['Client Brief', 'Final Design', 'Material Marking'];
const errorMessage = (err, fallback) => {
  const detail = err.response?.data?.detail || err.response?.data?.message;
  if (Array.isArray(detail)) return detail.map((item) => `${item.loc?.filter((part) => part !== 'body').join(' → ') || 'Field'}: ${item.msg}`).join(' · ');
  return detail || fallback;
};

export default function BudgetEstimator() {
  const [form, setForm] = useState(blank);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [files, setFiles] = useState({});
  const [exhibitions, setExhibitions] = useState([]);
  const [exhibitionsLoading, setExhibitionsLoading] = useState(true);
  const [customCities, setCustomCities] = useState([]);
  const [newCity, setNewCity] = useState('');
  const [addingCity, setAddingCity] = useState(false);
  const [questions, setQuestions] = useState(null);
  const [answers, setAnswers] = useState({});

  useEffect(() => {
    let active = true;
    axios.get('/api/exhibitions')
      .then(({ data }) => { if (active) setExhibitions(data); })
      .catch((err) => {
        if (active) setError(errorMessage(err, 'Could not load exhibitions.'));
      })
      .finally(() => { if (active) setExhibitionsLoading(false); });
    return () => { active = false; };
  }, []);

  const cities = [...new Set([...METRO_CITIES, ...customCities, form.city].filter(Boolean))];
  const invalidateEstimate = () => {
    setResult(null);
    setQuestions(null);
    setAnswers({});
  };
  const change = (event) => {
    invalidateEstimate();
    setForm({ ...form, [event.target.name]: event.target.value });
  };
  const selectExhibition = (event) => {
    const exhibition = exhibitions.find((item) => item.id === Number(event.target.value));
    invalidateEstimate();
    setForm((current) => ({
      ...current,
      exhibition_id: event.target.value,
      event_name: exhibition?.name || '',
      city: exhibition?.city || '',
      venue: exhibition?.venue || '',
      event_start_date: exhibition?.start_date || '',
      event_end_date: exhibition?.end_date || '',
    }));
  };
  const selectCity = (event) => {
    if (event.target.value === '__add__') {
      setAddingCity(true);
      setNewCity('');
      return;
    }
    setAddingCity(false);
    invalidateEstimate();
    setForm((current) => ({ ...current, city: event.target.value }));
  };
  const addCity = () => {
    const city = newCity.trim().replace(/\s+/g, ' ');
    if (city.length < 2) {
      setError('Enter a city name with at least 2 characters.');
      return;
    }
    setCustomCities((current) => current.includes(city) ? current : [...current, city]);
    setForm((current) => ({ ...current, city }));
    invalidateEstimate();
    setNewCity('');
    setAddingCity(false);
    setError('');
  };
  const chooseFile = (category, file) => {
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      setError(`${category} must be 20 MB or smaller.`);
      return;
    }
    setError('');
    setFiles((current) => ({ ...current, [category]: file }));
  };
  const payload = () => ({
    ...form,
    exhibition_id: form.exhibition_id ? Number(form.exhibition_id) : null,
    stall_size_sqm: Number(form.stall_size_sqm),
    open_sides: Number(form.open_sides),
    client_budget: form.client_budget ? Number(form.client_budget) * 100000 : null,
    installation_deadline: form.installation_deadline || null,
    event_start_date: form.event_start_date || null,
    event_end_date: form.event_end_date || null,
  });
  const estimateRequest = () => ({ estimate: payload(), clarifications: answers });
  const clientBudgetLabel = form.client_budget ? rupees.format(Number(form.client_budget) * 100000) : 'Not provided';
  const calculateFinal = async (event) => {
    event?.preventDefault();
    setLoading(true);
    setError('');
    try {
      setResult((await axios.post(`${API}/calculate`, estimateRequest())).data);
    } catch (err) {
      setError(errorMessage(err, 'Could not calculate the estimate.'));
    } finally {
      setLoading(false);
    }
  };
  const startEstimate = async (event) => {
    event?.preventDefault();
    if (questions?.length) {
      if (questions.some((question) => !answers[question.id])) {
        setError('Answer each budget question before generating the final estimate.');
        return;
      }
      await calculateFinal();
      return;
    }
    setLoading(true);
    setError('');
    try {
      const response = await axios.post(`${API}/clarifications`, payload());
      if (response.data.questions?.length) {
        setQuestions(response.data.questions);
        setMessage('A few scope choices need confirmation before the final estimate.');
      } else {
        await calculateFinal();
      }
    } catch (err) {
      setError(errorMessage(err, 'Could not review the estimate requirements.'));
    } finally {
      setLoading(false);
    }
  };
  const save = async () => {
    if (!result) return;
    let estimate;
    setSaving(true);
    setError('');
    setMessage('');
    try {
      estimate = result.id ? result : (await axios.post(API, estimateRequest())).data;
      for (const [category, file] of Object.entries(files)) {
        if (!file || estimate.attachments?.some((item) => item.category === category && item.name === file.name)) continue;
        const body = new FormData();
        body.append('file', file);
        try {
          estimate = (await axios.post(`${API}/${estimate.id}/attachments?category=${encodeURIComponent(category)}`, body)).data;
        } catch (err) {
          throw new Error(`${category}: ${errorMessage(err, 'upload failed.')}`, { cause: err });
        }
      }
      setResult(estimate);
      setMessage(`${estimate.estimate_code} saved successfully.`);
    } catch (err) {
      if (estimate?.id) setResult(estimate);
      setError(err.message || errorMessage(err, 'Could not save the estimate.'));
    } finally {
      setSaving(false);
    }
  };

  return <section className="budget-estimator">
    <header>
      <div>
        <p>SALES PRICING WORKSPACE</p>
        <h2>AI Budget Estimator</h2>
        <span>Build a margin-safe event quote from stall, city, and delivery requirements.</span>
      </div>
      <span className="budget-rule">Minimum gross margin: 10%</span>
    </header>
    {error && <div className="budget-alert error">{error}</div>}
    {message && <div className="budget-alert success">{message}</div>}
    <div className="budget-layout">
      <form className="budget-form" onSubmit={startEstimate}>
        <h3>Event & stall requirements</h3>
        <div className="budget-fields">
          <label>Exhibition / event
            <select value={form.exhibition_id} onChange={selectExhibition} disabled={exhibitionsLoading} required>
              <option value="">{exhibitionsLoading ? 'Loading exhibitions…' : 'Select an exhibition'}</option>
              {exhibitions.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.city}</option>)}
            </select>
          </label>
          <div className="city-field">
            <label>City
              <select value={addingCity ? '__add__' : form.city} onChange={selectCity} required>
                {cities.map((city) => <option key={city} value={city}>{city}</option>)}
                <option value="__add__">+ Add more city…</option>
              </select>
            </label>
            {addingCity && <div className="city-add">
              <input autoFocus value={newCity} onChange={(event) => setNewCity(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addCity(); } }} placeholder="Enter city name" />
              <button type="button" onClick={addCity}>Add</button>
              <button type="button" className="city-cancel" onClick={() => setAddingCity(false)}>Cancel</button>
            </div>}
          </div>
          <Field label="Venue" name="venue" value={form.venue} onChange={change} />
          <Field label="Stall size (sqm)" name="stall_size_sqm" type="number" min="1" value={form.stall_size_sqm} onChange={change} required />
          <Select label="Open sides" name="open_sides" value={form.open_sides} onChange={change} options={['1', '2', '3', '4']} />
          <Field label="Event start" name="event_start_date" type="date" value={form.event_start_date} onChange={change} />
          <Field label="Event end" name="event_end_date" type="date" value={form.event_end_date} onChange={change} />
          <Field label="Installation deadline" name="installation_deadline" type="datetime-local" value={form.installation_deadline} onChange={change} />
          <label className="budget-input">Client budget (₹ Lakhs)
            <input name="client_budget" type="number" min="0" step="0.1" value={form.client_budget} onChange={change} placeholder="4.9" />
            <small>Enter 4.9 for ₹4.9L · Current value: {clientBudgetLabel}</small>
          </label>
        </div>
        <h3>Reference files</h3>
        <div className="budget-uploads">
          {uploadCategories.map((category) => <label key={category}>
            <FileUp size={16} />
            <span>{category}<small>{files[category]?.name || 'Choose a file from Downloads or any folder · max 20 MB'}</small></span>
            <input type="file" onChange={(event) => { chooseFile(category, event.target.files?.[0]); event.target.value = ''; }} />
          </label>)}
        </div>
        {questions?.length > 0 && <section className="budget-clarifications">
          <div><small>AI REVIEW · CONFIRM WITH CLIENT</small><h3>Clarify the scope before pricing</h3><p>These questions appear only because the current requirements materially exceed the safe budget range.</p></div>
          {questions.map((question) => <label key={question.id}>{question.label}<small>{question.help_text}</small>
            <select required value={answers[question.id] || ''} onChange={(event) => setAnswers((current) => ({ ...current, [question.id]: event.target.value }))}>
              <option value="">Select an answer</option>
              {question.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>)}
        </section>}
        <button className="budget-calculate" disabled={loading || exhibitionsLoading}><Calculator size={17} />{loading ? 'Reviewing…' : questions?.length ? 'Generate final estimate' : 'Check scope & budget'}</button>
      </form>
      <aside className="budget-result">
        {!result ? <div className="budget-empty"><Sparkles size={28} /><h3>Estimate preview</h3><p>Choose an exhibition and reference files, then enter stall details to calculate a profit-safe selling price.</p></div> : <>
          <div className="budget-result-head"><div><small>AI ESTIMATE · {result.ai_provider}</small><h3>{result.budget_status}</h3></div><button onClick={save} disabled={saving || !result.budget_feasible}><Save size={16} />{saving ? 'Saving…' : result.budget_feasible ? result.id ? 'Upload selected files' : 'Save estimate & upload files' : 'Budget changes required'}</button></div>
          <div className="budget-totals"><Metric label="Client budget" value={clientBudgetLabel} /><Metric label={result.budget_feasible ? 'Recommended selling price' : 'Maximum allowed selling price'} value={rupees.format(result.recommended_selling_price)} />{result.budget_feasible ? <Metric label="Expected gross margin" value={`${result.expected_gross_margin}%`} good /> : <Metric label="Required cost reduction" value={rupees.format(result.cost_reduction_required)} />}</div>
          {result.budget_feasible ? <div className="budget-costs">{result.items.map((item) => <div key={item.category}><span>{item.category}</span><strong>{rupees.format(item.estimated_cost)}</strong></div>)}</div> : <div className="budget-blocker"><strong>This scope cannot be quoted.</strong><p>Confirm lower-cost options with the client and generate the estimate again. The total of all line items must be no more than 90% of the client budget to preserve the minimum 10% margin.</p></div>}
          <div className="budget-ai"><Sparkles size={17} /><p>{result.ai_summary}</p></div>
        </>}
      </aside>
    </div>
  </section>;
}

function Field({ label, ...props }) { return <label>{label}<input {...props} /></label>; }
function Select({ label, options, ...props }) { return <label>{label}<select {...props}>{options.map((option) => <option key={option}>{option}</option>)}</select></label>; }
function Metric({ label, value, good }) { return <div className={good ? 'good' : ''}><small>{label}</small><strong>{value}</strong></div>; }
