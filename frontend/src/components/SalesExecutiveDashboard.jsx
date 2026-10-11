import { useState } from 'react';
import { BarChart3, Blocks, Building2, CalendarDays, Calculator, ClipboardCheck, FileText, FolderLock, MessagesSquare, ReceiptText, UserRound, UserRoundCheck } from 'lucide-react';
import BudgetEstimator from './BudgetEstimator';
import BoothManagement from './BoothManagement';
import ClientManagement from './ClientManagement';
import CommunicationManagement from './CommunicationManagement';
import DocumentManagement from './DocumentManagement';
import SalesFiles from './SalesFiles';
import ExhibitionManagement from './ExhibitionManagement';
import LeadManagement from './LeadManagement';
import InvoiceManagement from './InvoiceManagement';
import ManagerProfile from './ManagerProfile';
import WorkspaceHeaderActions from './WorkspaceHeaderActions';
import QuotationManagement from './QuotationManagement';
import TaskCalendar from './TaskCalendar';
import ReportsAnalytics from './ReportsAnalytics';
import KpiDashboard from './KpiDashboard';
import DesignCoordination from './DesignCoordination';
import BrandMark from './BrandMark';

const titles={leads:'Lead workspace',clients:'Client workspace',exhibitions:'Exhibition workspace',booths:'Booth availability',designs:'Design coordination',quotations:'Quotation workspace',budget:'Budget estimator',invoices:'Invoice workspace',tasks:'Tasks & calendar','sales-files':'Sales file library',documents:'Document library',communications:'Communication center',reports:'My reports',profile:'My profile'};
const nav=[['leads','My leads',UserRoundCheck],['clients','My clients',Building2],['exhibitions','Exhibitions',CalendarDays],['booths','Booths & stalls',Blocks],['designs','Design requests',ClipboardCheck],['quotations','Quotations',FileText],['invoices','Invoices',ReceiptText],['tasks','Tasks & calendar',ClipboardCheck],['sales-files','Sales files',FolderLock],['documents','Documents',FolderLock],['communications','Communications',MessagesSquare],['reports','Reports & analytics',BarChart3],['profile','My profile',UserRound]];
titles.kpis='Business KPIs';
nav.unshift(['kpis','Business KPIs',BarChart3]);
nav.splice(6,0,['budget','Budget estimator',Calculator]);

export default function SalesExecutiveDashboard({user,onLogout,onUserUpdated}){
  const [view,setView]=useState('leads');
  const content=view==='kpis'?<KpiDashboard/>:view==='leads'?<LeadManagement user={user}/>:view==='clients'?<ClientManagement/>:view==='exhibitions'?<ExhibitionManagement user={user}/>:view==='booths'?<BoothManagement user={user}/>:view==='designs'?<DesignCoordination user={user}/>:view==='quotations'?<QuotationManagement user={user}/>:view==='budget'?<BudgetEstimator/>:view==='invoices'?<InvoiceManagement user={user}/>:view==='tasks'?<TaskCalendar user={user}/>:view==='sales-files'?<SalesFiles/>:view==='documents'?<DocumentManagement/>:view==='communications'?<CommunicationManagement/>:view==='reports'?<ReportsAnalytics user={user}/>:<ManagerProfile user={user} onUserUpdated={onUserUpdated}/>;
  return <div className="crm-dashboard-shell" style={styles.page}><aside className="crm-role-sidebar" style={styles.sidebar}><div style={styles.brand}><BrandMark size={24}/></div>{nav.map(([key,label,Icon])=><button key={key} onClick={()=>setView(key)} style={{...styles.nav,...(view===key?styles.active:{})}}><Icon size={18}/> {label}</button>)}<div className="crm-sidebar-identity" style={styles.identity}><strong>{user.name}</strong><span>Sales Executive</span></div></aside><main className="crm-role-main" style={styles.main}><header className="crm-role-header" style={styles.header}><div><p style={styles.eyebrow}>SALES EXECUTIVE</p><h1 style={styles.title}>{titles[view]}</h1></div><WorkspaceHeaderActions user={user} onProfile={()=>setView('profile')} onSettings={()=>setView('profile')} onLogout={onLogout}/></header>{content}</main></div>;
}

const styles={page:{minHeight:'100vh',display:'flex',background:'#f4f7fb',color:'#172033',fontFamily:'Inter,ui-sans-serif,system-ui,sans-serif'},sidebar:{position:'sticky',top:0,width:238,height:'100vh',boxSizing:'border-box',display:'flex',flexDirection:'column',padding:'28px 18px 20px',background:'#10213f',color:'white',overflowY:'auto'},brand:{display:'flex',alignItems:'center',gap:10,padding:'0 10px 28px',fontSize:19,fontWeight:800},nav:{display:'flex',alignItems:'center',gap:10,width:'100%',marginBottom:5,padding:'11px 13px',border:0,borderRadius:9,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14,fontWeight:650,textAlign:'left'},active:{background:'#20385f',color:'white'},identity:{display:'grid',gap:2,marginTop:18,padding:'11px 13px',border:'1px solid #354d72',borderRadius:9},logout:{display:'flex',alignItems:'center',gap:10,marginTop:'auto',padding:'11px 12px',border:0,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14},main:{flex:1,minWidth:0,maxWidth:1320,margin:'0 auto',padding:'44px clamp(24px,5vw,68px) 64px'},header:{display:'flex',alignItems:'center',justifyContent:'space-between',gap:20},eyebrow:{color:'#2563eb',fontSize:11,fontWeight:800,letterSpacing:'.12em'},title:{margin:'7px 0 8px',color:'#13213a',fontSize:'clamp(29px,4vw,42px)',fontWeight:750,letterSpacing:'-.045em'},subtitle:{color:'#64748b',fontSize:15},avatar:{display:'grid',placeItems:'center',width:44,height:44,padding:0,overflow:'hidden',border:0,borderRadius:'50%',background:'#dbeafe',color:'#1d4ed8',cursor:'pointer',fontWeight:800},avatarImage:{width:'100%',height:'100%',objectFit:'cover'}};
