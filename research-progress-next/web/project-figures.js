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
  return {render};
})();
