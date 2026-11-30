(() => {
  const endpoint = 'api/team/project-figures';
  const projectIds = new Set(['AD-S20', 'RES-SPATIAL-AQA', 'AD-EXPLAIN', 'PIPE-MOSS-DIAR']);
  let request;

  function load() {
    if (!request) {
      request = fetch(endpoint).then(response => {
        if (!response.ok) throw new Error('项目图表暂不可用');
        return response.json();
      }).catch(error => {
        request = null;
        throw error;
      });
    }
    return request;
  }

  function element(tag, text) {
    const result = document.createElement(tag);
    if (text !== undefined) result.textContent = text;
    return result;
  }

  function sourceTable(headers, rows) {
    const details = element('details'), table = element('table');
    details.append(element('summary', '查看绘图数据'));
    const header = table.createTHead().insertRow();
    for (const text of headers) {
      const th = element('th', text);
      th.scope = 'col';
      header.append(th);
    }
    const body = table.createTBody();
    for (const values of rows) {
      const tr = body.insertRow();
      for (const value of values) tr.insertCell().textContent = value;
    }
    details.append(table);
    return details;
  }

  function canvas(width, height, label) {
    return d3.create('svg').attr('viewBox', `0 0 ${width} ${height}`)
      .attr('role', 'img').attr('aria-label', label).attr('font-family', 'inherit');
  }

  function label(svg, x, y, text, align = 'start') {
    return svg.append('text').attr('x', x).attr('y', y).attr('text-anchor', align)
      .attr('fill', '#374557').attr('font-size', 15).text(text);
  }

  function rmsChart(figure, rows) {
    figure.append(element('strong', '空间定位与空间关系的验证准确率'));
    figure.append(element('figcaption', 'w_only · 阶段 C · 种子 3407。两个任务各用 128 条固定验证样本，统计 grounded Stage-2 准确率。'));
    const svg = canvas(420, 192, '两个任务的准确率随训练步数变化，具体数值见下方绘图数据。');
    const x = d3.scaleLinear().domain(d3.extent(rows, d => d[0])).range([47, 390]);
    const y = d3.scaleLinear().domain([0, 1]).range([149, 16]);
    for (const pct of [0, 0.25, 0.5, 0.75, 1]) {
      svg.append('line').attr('x1', 45).attr('x2', 392).attr('y1', y(pct)).attr('y2', y(pct))
        .attr('stroke', '#dce1e7');
      label(svg, 42, y(pct) + 4, `${pct * 100}%`, 'end');
    }
    const mid = rows[Math.floor(rows.length / 2)][0];
    for (const step of new Set([rows[0][0], mid, rows[rows.length - 1][0]])) {
      label(svg, x(step), 169, step, 'middle');
    }
    label(svg, 216, 188, '训练步数', 'middle');
    for (const [index, name, color] of [[1, '声源定位（SL）', '#235b8b'], [2, '空间关系（SR）', '#9a531b']]) {
      const line = d3.line().x(d => x(d[0])).y(d => y(d[index] / 128));
      svg.append('path').attr('d', line(rows)).attr('fill', 'none').attr('stroke', color)
        .attr('stroke-dasharray', index === 2 ? '6 3' : null).attr('stroke-width', 2.6);
      for (const row of rows) {
        svg.append('circle').attr('cx', x(row[0])).attr('cy', y(row[index] / 128)).attr('r', 2.8)
          .attr('fill', color).append('title').text(`${name} · ${row[0]} 步 · ${row[index]}/128`);
      }
    }
    figure.append(svg.node(), element('small', '蓝色实线为声源定位（SL），棕色虚线为空间关系（SR）。'));
    const readable = rows.map(([step, sl, sr]) =>
      [step, ...[sl, sr].map(n => `${n}/128（${(n / 128 * 100).toFixed(1)}%）`)]);
    figure.append(sourceTable(['训练步数', '声源定位', '空间关系'], readable),
      element('small', '来源 · rms-aqa-spatial-omni-20261025 / runs / moss-w_only-s3407-C / metrics-step-*.json'));
  }

  function packageChart(figure, rows) {
    const totalBytes = d3.sum(rows, d => d[2]), files = d3.sum(rows, d => d[1]);
    const size = bytes => (bytes / 1e9).toFixed(2) + ' GB';
    figure.append(element('strong', 'S20 发布包的存储构成'),
      element('figcaption', `版本 ad_s20_20261111 · 清单共 ${files} 个文件，合计 ${size(totalBytes)}。条形长度按文件大小绘制。`));
    const svg = canvas(420, rows.length * 40 + 5, 'S20 运行文件的磁盘占用，按组件大小排列，完整分项见绘图数据。');
    const scale = d3.scaleLinear().domain([0, d3.max(rows, d => d[2])]).range([0, 410]);
    rows.forEach(([name, , bytes], i) => {
      const y = 15 + i * 40;
      label(svg, 2, y, name);
      label(svg, 411, y, size(bytes), 'end');
      svg.append('rect').attr('x', 2).attr('y', y + 6).attr('width', scale(bytes))
        .attr('height', 7).attr('rx', 2).attr('fill', '#41719a');
    });
    figure.append(svg.node(), sourceTable(['组件', '文件数', '大小（字节）'],
      rows.map(([name, count, bytes]) => [name, count, bytes.toLocaleString('zh-CN')])),
      element('small', '来源 · ad_s20_20261111 / manifests / weights_runtime.manifest.json、acceptance.json'));
  }

  function testChart(figure, rows) {
    const total = d3.sum(rows, d => d[1]);
    figure.append(element('strong', '离线包验收通过的测试'),
      element('figcaption', `共 ${total} 项，按测试套件统计。覆盖范围为软件接口和报告格式。`));
    const height = 21 + rows.length * 40;
    const svg = canvas(420, height, '通过的软件验收测试数量，分项数据见下方。');
    const x = d3.scaleLinear().domain([0, total]).range([0, 284]);
    rows.forEach(([name, number], i) => {
      const y = 10 + i * 40;
      label(svg, 4, y + 16, name);
      svg.append('rect').attr('x', 86).attr('y', y).attr('width', x(number)).attr('height', 21)
        .attr('rx', 2).attr('fill', '#41719a');
      label(svg, 94 + x(number), y + 16, `${number} 项`);
    });
    figure.append(svg.node(), sourceTable(['测试套件', '通过数量'], rows),
      element('small', '来源 · ad_explainability_20261128_v1 / verification / test_results.xml、summary.json'));
  }

  function architecture(figure) {
    const path = `${endpoint}/PIPE-MOSS-DIAR`;
    figure.append(element('strong', 'MOSS-Transcribe-Diarize 基础模型架构'),
      element('figcaption', 'OpenMOSS 上游模型示意图，收录于双说话人分轨转写工具的共享发布包。'));
    const image = element('img');
    image.loading = 'lazy';
    image.alt = 'OpenMOSS 转写和说话人分离模型架构原图';
    image.src = `${path}/architecture.png`;
    const original = element('a');
    original.href = image.src;
    original.target = '_blank';
    original.rel = 'noopener';
    original.append(image);
    const source = element('small', '来源 · MOSS / assets / Model_Architecture.png · ');
    const license = element('a', 'Apache-2.0 许可');
    license.href = `${path}/LICENSE.txt`;
    source.append(license);
    figure.append(original, source);
  }

  function render(projectId) {
    if (!projectIds.has(projectId)) return null;
    const figure = element('figure');
    figure.className = 'project-figure';
    figure.hidden = true;
    load().then(catalog => {
      const data = catalog[projectId];
      if (!data) return;
      if (projectId === 'AD-S20') packageChart(figure, data.rows);
      if (projectId === 'RES-SPATIAL-AQA') rmsChart(figure, data.rows);
      if (projectId === 'AD-EXPLAIN') testChart(figure, data.rows);
      if (projectId === 'PIPE-MOSS-DIAR') architecture(figure);
      figure.hidden = false;
    }).catch(() => {});
    return figure;
  }

  window.TeamProjectFigures = {render};
})();
