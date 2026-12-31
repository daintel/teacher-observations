import { tr, localeTag } from './i18n';
import { useState } from 'react';
import { ChevronLeft, ChevronRight, FileSpreadsheet, Image as ImageIcon } from 'lucide-react';

type ChartValue = string | number | null;
interface Chart {
  id:string; title:string; columns:string[]; rows:ChartValue[][]; unit:string; maxValue:number|null; wide:boolean;
}
interface MatrixAxis {id:string;label:string}
interface Matrix {
  rows:MatrixAxis[];columns:MatrixAxis[];cells:{rowId:string;columnId:string;count:number}[];
}
interface Followup {
  _id:string;number:string;lessonTopic?:string;teacher?:string;observer?:string;department?:string;conclusion:string;observationDate?:string;
}
export interface AnalyticsData {
  totalCount:number;confirmedCount:number;pendingCount:number;overdueCount:number;
  coveragePercent:number|null;coveredTeachers:number;eligibleTeachers:number;planPercent:number|null;visitsRequired:number;
  averageHours:number|null;charts:Chart[];matrixView:Matrix;followups:Followup[];
}
const colors = ['#177A6B','#477EB4','#D6A047','#9275B8'];
const format = (value:number|null|undefined, unit='') => value == null ? '—' : Number(value.toFixed(2)).toLocaleString(localeTag()) + unit;
const PAGE_SIZE=20;

function exportUrl(id:string, kind:'png'|'xlsx', query:string, extra:Record<string,string>={}) {
  const params = new URLSearchParams(query);
  Object.entries(extra).forEach(([key,value]) => params.set(key,value));
  return '/api/admin/analytics/charts/' + id + '/' + kind + '?' + params.toString();
}
function ExportLinks({id,query,extra={},png=true}:{id:string;query:string;extra?:Record<string,string>;png?:boolean}) {
  return <div className="chart-export-links">
    {png && <a className="button secondary chart-export" href={exportUrl(id,'png',query,extra)} title={tr("Скачать текущий график")}><ImageIcon size={15}/> PNG</a>}
    <a className="button secondary chart-export" href={exportUrl(id,'xlsx',query)} title={tr("Скачать все данные графика")}><FileSpreadsheet size={15}/> XLSX</a>
  </div>;
}
function Pagination({offset,total,size,onChange,label}:{offset:number;total:number;size:number;onChange:(offset:number)=>void;label?:string}) {
  if(total<=size)return null;
  return <div className="chart-pagination"><span>{label ? label + ' · ' : ''}{offset+1}–{Math.min(offset+size,total)} {tr("из")} {total}</span><div>
    <button className="icon-button" aria-label={(label ?? tr("График"))+tr(": предыдущая страница")} disabled={offset===0} onClick={()=>onChange(Math.max(0,offset-size))}><ChevronLeft size={17}/></button>
    <button className="icon-button" aria-label={(label ?? tr("График"))+tr(": следующая страница")} disabled={offset+size>=total} onClick={()=>onChange(offset+size)}><ChevronRight size={17}/></button>
  </div></div>;
}
function ChartCard({chart,query}:{chart:Chart;query:string}) {
  const [offset,setOffset] = useState(0);
  const values = chart.rows.flatMap(row=>row.slice(1)).filter((value):value is number => typeof value==='number');
  const maximum=Math.max(1,chart.maxValue ?? 0,...values);
  const rows=chart.rows.slice(offset,offset+PAGE_SIZE);
  return <section className={'panel admin-chart expanded-chart ' + (chart.wide?'admin-wide':'')}>
    <div className="chart-heading"><h3>{chart.title}</h3><ExportLinks id={chart.id} query={query} extra={{offset:String(offset),limit:String(PAGE_SIZE)}}/></div>
    {chart.columns.length>2 && <div className="chart-legend">{chart.columns.slice(1).map((label,index)=><span key={label}><i style={{background:colors[index%colors.length]}}/>{tr(label)}</span>)}</div>}
    {!rows.length ? <div className="chart-empty">{tr("Нет данных за выбранный период")}</div> : <div className="expanded-bars">
      {rows.map((row,index)=><div className="chart-row" key={String(row[0])+index}><div className="chart-row-label">{row[0]}</div><div className="chart-row-series">
        {row.slice(1).map((value,seriesIndex)=><div className="chart-series" key={seriesIndex}><div className="chart-track"><div className="chart-fill" style={{width:typeof value==='number'? Math.max(0,value/maximum*100)+'%':'0%',background:colors[seriesIndex%colors.length]}}/></div><span className="chart-value">{typeof value==='number'?format(value,chart.unit):'—'}</span></div>)}
      </div></div>)}
    </div>}
    <Pagination offset={offset} total={chart.rows.length} size={PAGE_SIZE} onChange={setOffset}/>
  </section>;
}

function MatrixCard({matrix,query}:{matrix:Matrix;query:string}) {
  const [rowOffset,setRowOffset]=useState(0);
  const [columnOffset,setColumnOffset]=useState(0);
  const size=12;
  const rows=matrix.rows.slice(rowOffset,rowOffset+size), columns=matrix.columns.slice(columnOffset,columnOffset+size);
  const counts=new Map(matrix.cells.map(cell=>[cell.rowId+'|'+cell.columnId,cell.count]));
  const maximum=Math.max(1,...matrix.cells.map(cell=>cell.count));
  return <section className="panel admin-chart admin-wide expanded-chart">
    <div className="chart-heading"><h3>{tr("Матрица взаимопосещений")}</h3><ExportLinks id="matrix" query={query} extra={{rowOffset:String(rowOffset),columnOffset:String(columnOffset),limit:String(size)}}/></div>
    {rows.length && columns.length ? <><div className="records-table-wrap"><table className="records-table matrix-table"><thead><tr><th>{tr("Наблюдатель / посещённый")}</th>{columns.map(column=><th key={column.id}>{column.label}</th>)}</tr></thead><tbody>{rows.map(row=><tr key={row.id}><th>{row.label}</th>{columns.map(column=>{const count=counts.get(row.id+'|'+column.id)??0;return <td key={column.id} style={{background:count?'rgba(23,122,107,'+(.12+.68*count/maximum)+')':'#f7faf9',color:count>maximum*.65?'white':'#254544'}}>{count}</td>;})}</tr>)}</tbody></table></div>
      <Pagination label={tr("Наблюдатели")} offset={rowOffset} total={matrix.rows.length} size={size} onChange={setRowOffset}/><Pagination label={tr("Посещённые")} offset={columnOffset} total={matrix.columns.length} size={size} onChange={setColumnOffset}/></> : <div className="chart-empty">{tr("Нет данных для матрицы.")}</div>}
  </section>;
}

function FollowupList({items,query}:{items:Followup[];query:string}) {
  const [offset,setOffset]=useState(0);
  const size=15;
  return <section className="panel admin-chart admin-wide expanded-chart">
    <div className="chart-heading"><div><h3>{tr("Повторные посещения и рассмотрение C3–C4")}</h3><p className="muted">{items.length} {tr("листов")}</p></div><ExportLinks id="followups" query={query} png={false}/></div>
    {items.length ? <div className="records-table-wrap"><table className="records-table admin-table followup-table"><thead><tr><th>{tr("Лист")}</th><th>{tr("Преподаватель")}</th><th>{tr("Подразделение")}</th><th>{tr("Заключение")}</th><th>{tr("Дата")}</th></tr></thead><tbody>{items.slice(offset,offset+size).map(item=><tr key={item._id}><td><strong>{item.lessonTopic || tr("Лист наблюдения")}</strong><small>{item.number}</small></td><td>{item.teacher || '—'}</td><td>{item.department || '—'}</td><td><span className="status status-returned">{item.conclusion}</span></td><td>{item.observationDate ? new Date(item.observationDate).toLocaleDateString(localeTag()) : '—'}</td></tr>)}</tbody></table></div> : <div className="chart-empty">{tr("Листы с заключениями C3 и C4 отсутствуют.")}</div>}
    <Pagination offset={offset} total={items.length} size={size} onChange={setOffset}/>
  </section>;
}

export function AdminAnalytics({data,query,demoMode}:{data:AnalyticsData;query:string;demoMode:boolean}) {
  return <div className="analytics-dashboard">
    <div className="analytics-summary-grid">
      <div className="summary-card"><div><span>{tr("Всего листов")}</span><strong>{data.totalCount}</strong></div></div>
      <div className="summary-card"><div><span>{demoMode?tr("Подтверждено (демо)"):tr("Подтверждено с двумя ЭЦП")}</span><strong>{data.confirmedCount}</strong></div></div>
      <div className="summary-card"><div><span>{tr("Охват преподавателей")}</span><strong>{format(data.coveragePercent,'%')}</strong><small>{data.coveredTeachers} {tr("из")} {data.eligibleTeachers}</small></div></div>
      <div className="summary-card"><div><span>{tr("Выполнение нормы")}</span><strong>{format(data.planPercent,'%')}</strong><small>{tr("Норма:")} {data.visitsRequired} {tr("на преподавателя")}</small></div></div>
      <div className="summary-card"><div><span>{tr("На согласовании")}</span><strong>{data.pendingCount}</strong></div></div>
      <div className="summary-card"><div><span>{tr("Просрочено")}</span><strong>{data.overdueCount}</strong></div></div>
      <div className="summary-card"><div><span>{tr("Среднее согласование")}</span><strong>{format(data.averageHours,tr(" ч."))}</strong></div></div>
    </div>
    <div className="notice success">{demoMode?tr("Статистика посещений рассчитана по подтверждённым демонстрационным листам."):tr("Статистика посещений рассчитана по подтверждённым корпоративным листам с двумя ЭЦП.")}</div>
    <div className="admin-charts expanded-charts">{data.charts.map(chart=><ChartCard key={chart.id} chart={chart} query={query}/>)}
      <FollowupList items={data.followups} query={query}/><MatrixCard matrix={data.matrixView} query={query}/>
    </div>
  </div>;
}
