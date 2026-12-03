'use strict';

const workbookFigures = (() => {
  const colors = ['#286d7b', '#985525', '#66539b', '#a63f68', '#526736'];
  const dashes = ['', '6 3', '2 3', '8 3 2 3', '10 4'];

  function valueTable(columns, rows, title) {
    const scroll = node('div', undefined, 'card-table-scroll');
    const table = node('table');
    table.setAttribute('aria-label', title);
    const header = table.createTHead().insertRow();
    const numeric = columns.map((_, i) => rows.every(row => row[i] == null || Number.isFinite(row[i])));
    columns.forEach((column, i) => {
      const th = node('th', column);
      th.scope = 'col';
      if (numeric[i]) th.className = 'card-number';
      header.append(th);
    });
    const body = table.createTBody();
    for (const values of rows) {
      const tr = body.insertRow();
      columns.forEach((_, i) => {
        const cell = tr.insertCell();
        cell.textContent = values[i] ?? '缺测';
        if (numeric[i]) cell.className = 'card-number';
      });
    }
    scroll.append(table);
    return scroll;
  }

  function lineChart(spec) {
    if (!window.d3 || spec.columns.length < 2) return null;
    const valid = Number.isFinite;
    const rows = spec.rows.filter(row => valid(row[0]));
    const ys = rows.flatMap(row => row.slice(1).filter(valid));
    if (!ys.length || new Set(rows.map(row => row[0])).size < 2) return null;
    const width = 480, height = 218, left = 52, right = 18, top = 12, bottom = 50;
    const x = d3.scaleLinear().domain(d3.extent(rows, row => row[0])).range([left, width - right]);
    const y = d3.scaleLinear().domain(d3.extent(ys)).range([height - bottom, top]);
    if (spec.unit === '%' && Math.min(...y.domain()) >= 0 && Math.max(...y.domain()) <= 100) y.domain([0, 100]);
    if (y.domain()[0] === y.domain()[1]) {
      const v = y.domain()[0], margin = Math.abs(v) * .05 || 1;
      y.domain([v-margin,v+margin]);
    }
    y.nice(4);
    const svg = d3.create('svg').attr('viewBox', `0 0 ${width} ${height}`)
      .attr('role','img').attr('aria-label', spec.alt || spec.title);
    svg.append('g').attr('class','card-chart-axis')
      .attr('transform',`translate(0,${height-bottom})`).call(d3.axisBottom(x).ticks(4).tickSize(4));
    svg.append('g').attr('class','card-chart-axis card-chart-grid')
      .attr('transform',`translate(${left},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(width - right - left)));
    svg.append('text').attr('class','card-axis-label').attr('x',(width+left-right)/2).attr('y',height-6)
      .attr('text-anchor','middle').text(spec.x_label || spec.columns[0]);
    const legend = node('div',undefined,'card-chart-legend');
    for (let i=1; i<spec.columns.length; i++) {
      const color=colors[(i-1)%colors.length], dash=dashes[(i-1)%dashes.length];
      const entry=node('span', spec.columns[i]);
      entry.style.setProperty('--series-color',color);
      entry.dataset.pattern=String((i-1)%dashes.length);
      legend.append(entry);
      // Keep explicit missing samples and reset boundaries in the supplied order.
      const observed = [];
      let previous;
      for (const row of spec.rows) {
        if (previous !== undefined && valid(row[0]) && row[0] < previous) observed.push(null);
        observed.push(row);
        previous = row[0];
      }
      const path=d3.line().defined(row=>row && valid(row[0]) && valid(row[i]))
        .x(row=>x(row[0])).y(row=>y(row[i]));
      svg.append('path').attr('d',path(observed)).attr('fill','none')
        .attr('stroke',color).attr('stroke-width',2.25).attr('stroke-dasharray',dash);
      // Single-point segments must remain visible when neighbouring values are absent.
      for (const row of rows.filter(row=>valid(row[i]))) {
        svg.append('circle').attr('cx',x(row[0])).attr('cy',y(row[i])).attr('r',2.3).attr('fill',color)
          .append('title').text(`${spec.columns[i]} · ${row[0]} · ${row[i]}${spec.unit || ''}`);
      }
    }
    const plot=node('div', undefined, 'card-chart-plot');
    const axisName = spec.y_label || '';
    const unit = spec.unit || '';
    const axisTitle = unit && axisName && !axisName.includes(unit) ? axisName + '（' + unit + '）' : (axisName || unit);
    if (axisTitle) plot.append(node('span',axisTitle,'card-axis-name'));
    plot.append(svg.node(),legend);
    return plot;
  }

  function bars(spec) {
    if (!window.d3 || spec.columns.length !== 2) return null;
    const values=spec.rows.map(row => row[1]).filter(Number.isFinite);
    if (!values.length) return null;
    const extent = [Math.min(0,...values),Math.max(0,...values)];
    if (extent[0] === extent[1]) extent[1] = 1;
    const x=d3.scaleLinear().domain(extent).range([0,100]);
    const plot=node('div',undefined,'card-bars');
    for (const [name,value] of spec.rows) {
      const label=node('span', name), number=node('strong', value == null ? '缺测' : [value,spec.unit].filter(v=>v != null).join(' '));
      const track=d3.create('svg').attr('viewBox','0 0 100 6').attr('preserveAspectRatio','none').attr('aria-hidden','true');
      if (Number.isFinite(value)) track.append('rect').attr('x',Math.min(x(0),x(value)))
        .attr('width',Math.abs(x(value)-x(0))).attr('height',6).attr('rx',1);
      const row=node('div',undefined,'card-bar-row');
      row.append(label, number, track.node()); plot.append(row);
    }
    return plot;
  }

  function enlarge(figure, visual, spec) {
    const open=node('button','放大图表','text-link');
    open.type='button';
    open.setAttribute('aria-haspopup','dialog');
    open.setAttribute('aria-label','放大图表 · '+spec.title);
    open.onclick=()=>{
      if (!visual.isConnected) return;
      const dialog=node('dialog',undefined,'card-figure-dialog');
      dialog.setAttribute('aria-label',spec.title || '图表');
      const heading=node('header');
      const close=node('button','关闭','secondary');
      close.type='button'; close.onclick=()=>dialog.close();
      heading.append(node('h4',spec.title),close);
      const viewport=node('div',undefined,'card-figure-viewport');
      viewport.tabIndex=0; viewport.append(visual.cloneNode(true));
      dialog.append(heading,viewport);
      if (spec.caption) dialog.append(node('p',spec.caption));
      dialog.addEventListener('close',()=>{ dialog.remove(); open.focus({preventScroll:true}); },{once:true});
      figure.append(dialog); dialog.showModal(); close.focus();
    };
    figure.append(open);
    return open;
  }

  function render(spec,experimentName) {
    const figure=node('figure',undefined,'workbook-figure');
    figure.append(node('h5',spec.title || '实验图表'));
    const caption=node('figcaption',spec.caption || '');
    if (spec.kind === 'image' && spec.image_url?.startsWith('api/team/project-cards/images/')) {
      const image=node('img');
      image.loading='lazy'; image.alt=spec.alt || spec.title;
      image.src=spec.image_url;
      figure.append(image);
      const zoom=enlarge(figure,image,spec);
      image.onerror=()=>{
        zoom.remove();
        image.replaceWith(node('p','图像暂时无法加载。','muted'));
      };
    }
    if (spec.columns?.length && spec.rows?.length) {
      const plot=spec.kind === 'line' ? lineChart(spec) : spec.kind === 'bar' ? bars(spec) : null;
      if (plot) {
        figure.append(plot);
        enlarge(figure,plot,spec);
      }
      const table=valueTable(spec.columns,spec.rows,spec.title);
      if (plot) {
        const disclosure=node('details',undefined,'card-figure-data');
        disclosure.append(node('summary','绘图数值'),table); figure.append(disclosure);
      } else figure.append(table);
    }
    if (caption.textContent) figure.append(caption);
    if (experimentName) figure.append(node('small','关联实验 · '+experimentName));
    const credit=[spec.attribution,spec.license].filter(Boolean).join(' · ');
    if (credit) figure.append(node('small',credit));
    if (spec.license_text) {
      const terms=node('details');
      terms.append(node('summary','许可说明'),node('pre',spec.license_text));
      figure.append(terms);
    }
    return figure;
  }
  function evaluation(group, {published=false}={}) {
    const figure=node('figure',undefined,'project-evaluation-figure'+(published ? ' published-evaluation-figure' : ''));
    const heading=node('header',undefined,'evaluation-heading');
    heading.append(node('span',published ? '同一论文 · 同一评测条件' : group.comparison==='same_protocol' ? '同条件对照' : '项目实测','evaluation-kicker'),
      node(published ? 'h4' : 'h3',group.title || group.metric));
    figure.append(heading);
    const metric=node('div',undefined,'evaluation-metric');
    metric.append(node('strong',group.metric));
    if (!published || typeof group.higher_is_better==='boolean') metric.append(node('span',group.higher_is_better===true ? '越高越好' :
      group.higher_is_better===false ? '越低越好' : '按评测定义解读'));
    figure.append(metric);
    const values=(group.values || []).filter(value=>Number.isFinite(value.value));
    const unit=group.unit || '';
    const format=value=>(value.approximate ? '约 ' : '')+value.value+(unit==='%' ? '%' : unit ? ' '+unit : '');
    if (values.length && window.d3) {
      // A shared axis is only used within this metric and its reviewed evaluation protocol.
      // Never truncate the zero baseline to exaggerate a small improvement.
      const numbers=values.map(value=>value.value);
      let domain=[Math.min(0,...numbers),Math.max(0,...numbers)];
      if (unit==='%' && domain[0]>=0 && domain[1]<=100) domain=[0,100];
      else {
        const name=String(group.metric || '').replace(/[\s_-]/g,'');
        const ratio=/(?:auc|auroc|auprc|accuracy|precision|recall|sensitivity|specificity|f1|full@\d+|hit@\d+|hitrate|准确率|正确率|召回|精确率|敏感度|特异度|命中率|错误率)/i.test(name)
          || /^(?:acc|bacc|ba|ap|map|mrr|ndcg)(?:@\d+)?$/i.test(name);
        if (ratio && !unit && domain[0]>=0 && domain[1]<=1) domain=[0,1];
      }
      if (domain[0]===domain[1]) domain[1]=1;
      const scale=d3.scaleLinear().domain(domain).range([0,100]);
      if (domain[1]!==1 && domain[1]!==100) scale.nice(4);
      const plot=node('div',undefined,'evaluation-chart');
      plot.setAttribute('role','img');
      plot.setAttribute('aria-label',group.metric+'：'+values.map(value=>value.name+' '+format(value)).join('；'));
      plot.dataset.metric=group.metric;
      plot.dataset.context=published ? 'published' : 'project';
      for (const value of values) {
        const row=node('div',undefined,'evaluation-bar-row');
        row.dataset.role=value.role==='baseline' ? 'baseline' : 'project';
        const label=node('div',undefined,'evaluation-bar-label');
        const name=node('span',value.name);
        name.append(node('small',published ? value.role==='baseline' ? '论文基线' : '论文方法' : value.role==='baseline' ? '基线' : '本项目'));
        label.append(name,node('strong',format(value)));
        const track=d3.create('svg').attr('viewBox','-1 0 102 8').attr('preserveAspectRatio','none').attr('aria-hidden','true');
        track.append('line').attr('x1',0).attr('x2',100).attr('y1',4).attr('y2',4).attr('class','evaluation-track');
        track.append('rect').attr('x',Math.min(scale(0),scale(value.value)))
          .attr('y',1).attr('width',Math.abs(scale(value.value)-scale(0))).attr('height',6).attr('rx',.4);
        // A zero is an observation, so it remains visible as a small marker.
        track.append('line').attr('x1',scale(value.value)).attr('x2',scale(value.value)).attr('y1',0).attr('y2',8)
          .attr('class','evaluation-endpoint');
        row.append(label,track.node()); plot.append(row);
      }
      const ticks=node('div',undefined,'evaluation-axis');
      const [minimum,maximum]=scale.domain();
      [minimum,(minimum+maximum)/2,maximum].forEach(value=>ticks.append(node('span',
        d3.format('.4~g')(value)+(unit==='%' ? '%' : unit ? ' '+unit : ''))));
      plot.append(ticks); figure.append(plot);
    } else if (values.length) {
      figure.append(valueTable(['方法',group.metric+(unit ? '（'+unit+'）' : '')],
        values.map(value=>[value.name,format(value)]),group.title || group.metric));
    } else figure.append(node('p','尚无可绘制的实测数值。','muted'));
    const caption=node('figcaption',undefined,'evaluation-context');
    for (const [label,text] of [['数据',group.dataset],['划分',group.split],['评测方式',group.protocol],['适用范围',group.scope]]) {
      if (!text) continue;
      const line=node('p'); line.append(node('span',label),document.createTextNode(text)); caption.append(line);
    }
    if (group.comparison!=='same_protocol') caption.append(node('p','尚无同一评测条件下的基线结果。','evaluation-comparison-note'));
    figure.append(caption);
    if (group.evidence?.length) {
      const evidence=node('details',undefined,'evaluation-evidence');
      evidence.append(node('summary','查看指标来源'));
      for (const source of group.evidence) {
        if (!source.quote) continue;
        const quote=node('blockquote',source.quote);
        if (source.fact_id) quote.append(node('cite',source.fact_id));
        evidence.append(quote);
      }
      figure.append(evidence);
    }
    return figure;
  }
  return {render,evaluation};
})();
