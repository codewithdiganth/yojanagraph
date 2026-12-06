// Interactive SVG Knowledge Graph renderer for YojanaGraph

export function renderKnowledgeGraph(svgEl, graphData, lang, onSelect) {
  if (!svgEl || !graphData) return;

  const width = 880;
  const height = 460;
  svgEl.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svgEl.innerHTML = "";

  const nodes = graphData.nodes || [];
  const edges = graphData.edges || [];

  const ns = "http://www.w3.org/2000/svg";
  const create = (tag, attrs = {}) => {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) {
      el.setAttribute(k, String(v));
    }
    return el;
  };

  // Soft elevation shadow filter for crisp nodes
  const defs = create("defs");
  const filter = create("filter", { id: "node-shadow", x: "-15%", y: "-15%", width: "130%", height: "130%" });
  filter.appendChild(create("feDropShadow", { dx: 0, dy: 3, stdDeviation: 4, "flood-color": "#0f172a", "flood-opacity": "0.10" }));
  defs.appendChild(filter);
  svgEl.appendChild(defs);

  const citizenNode = nodes.find((n) => n.type === "citizen");
  const allSchemeNodes = nodes.filter((n) => n.type === "scheme");

  // Prioritize conflicted + top optimal picks (up to 12 nodes) so SVG stays clean and non-overlapping
  const prioritized = [...allSchemeNodes].sort((a, b) => {
    const scoreA = (a.has_conflict ? 1e9 : 0) + (a.recommended ? 1e6 : 0) + Number(a.annual_benefit_inr || 0);
    const scoreB = (b.has_conflict ? 1e9 : 0) + (b.recommended ? 1e6 : 0) + Number(b.annual_benefit_inr || 0);
    return scoreB - scoreA;
  });
  const schemeNodes = prioritized.slice(0, 12);
  const shownIds = new Set(["citizen", ...schemeNodes.map((n) => n.id)]);
  const visibleEdges = edges.filter((e) => shownIds.has(e.source) && shownIds.has(e.target));

  if (!citizenNode) return;

  const cx = width / 2;
  const cy = height / 2;
  const positions = new Map();
  positions.set("citizen", { x: cx, y: cy });

  if (schemeNodes.length === 0) {
    const txt = create("text", {
      x: cx,
      y: cy + 78,
      "text-anchor": "middle",
      fill: "#64748b",
      "font-size": 14,
      "font-weight": 600,
    });
    txt.textContent =
      lang === "kn"
        ? "ಈ ಪ್ರೊಫೈಲ್‌ಗೆ ಯಾವುದೇ ಅರ್ಹ ಯೋಜನೆಗಳು ಕಂಡುಬಂದಿಲ್ಲ"
        : "No eligible schemes matched this profile. Try adjusting income or role.";
    svgEl.appendChild(txt);
  } else {
    const rx = Math.min(345, 235 + schemeNodes.length * 10);
    const ry = 172;
    schemeNodes.forEach((node, idx) => {
      const angle = (2 * Math.PI * idx) / schemeNodes.length - Math.PI / 2;
      positions.set(node.id, {
        x: cx + rx * Math.cos(angle),
        y: cy + ry * Math.sin(angle),
      });
    });
  }

  // Draw edges
  const edgeLayer = create("g");
  visibleEdges.forEach((edge) => {
    const p1 = positions.get(edge.source);
    const p2 = positions.get(edge.target);
    if (!p1 || !p2) return;

    if (edge.type === "conflict") {
      const mx = (p1.x + p2.x) / 2;
      const my = (p1.y + p2.y) / 2;
      const dx = mx - cx;
      const dy = my - cy;
      const cpx = mx + dx * 0.42;
      const cpy = my + dy * 0.42;

      const path = create("path", {
        d: `M ${p1.x} ${p1.y} Q ${cpx} ${cpy} ${p2.x} ${p2.y}`,
        fill: "none",
        stroke: "#dc2626",
        "stroke-width": 2.6,
        "stroke-dasharray": "6 4",
        style: "cursor: pointer;",
      });
      path.addEventListener("click", () => onSelect({ kind: "edge", data: edge }));
      edgeLayer.appendChild(path);

      const bx = (p1.x + 2 * cpx + p2.x) / 4;
      const by = (p1.y + 2 * cpy + p2.y) / 4;
      const badge = create("circle", {
        cx: bx,
        cy: by,
        r: 11,
        fill: "#dc2626",
        stroke: "#fff",
        "stroke-width": 2,
        style: "cursor: pointer;",
      });
      badge.addEventListener("click", () => onSelect({ kind: "edge", data: edge }));
      edgeLayer.appendChild(badge);

      const bang = create("text", {
        x: bx,
        y: by + 4,
        "text-anchor": "middle",
        fill: "#fff",
        "font-size": 11,
        "font-weight": 800,
        style: "pointer-events: none;",
      });
      bang.textContent = "!";
      edgeLayer.appendChild(bang);
    } else {
      const isRec = edge.type === "recommended";
      const line = create("line", {
        x1: p1.x,
        y1: p1.y,
        x2: p2.x,
        y2: p2.y,
        stroke: isRec ? "#059669" : "#d97706",
        "stroke-width": isRec ? 2.4 : 1.7,
        "stroke-dasharray": isRec ? "none" : "5 4",
        opacity: isRec ? 0.85 : 0.65,
      });
      edgeLayer.appendChild(line);
    }
  });
  svgEl.appendChild(edgeLayer);

  // Draw scheme nodes
  const nodeLayer = create("g");
  schemeNodes.forEach((node) => {
    const pos = positions.get(node.id);
    const g = create("g", { style: "cursor: pointer;", filter: "url(#node-shadow)" });
    g.addEventListener("click", () => onSelect({ kind: "node", data: node }));

    const fill = node.recommended ? "#ecfdf5" : "#fffbeb";
    const stroke = node.recommended ? "#059669" : "#d97706";

    g.appendChild(
      create("rect", {
        x: pos.x - 78,
        y: pos.y - 27,
        width: 156,
        height: 54,
        rx: 14,
        fill,
        stroke,
        "stroke-width": node.recommended ? 2.4 : 1.9,
      })
    );

    const rawTitle = lang === "kn" && node.label_kn ? node.label_kn : node.label;
    const shortTitle = rawTitle.length > 22 ? rawTitle.slice(0, 20) + "…" : rawTitle;

    const titleEl = create("text", {
      x: pos.x,
      y: pos.y - 5,
      "text-anchor": "middle",
      fill: "#0f172a",
      "font-size": 11,
      "font-weight": 700,
    });
    titleEl.textContent = shortTitle;
    g.appendChild(titleEl);

    const benefitEl = create("text", {
      x: pos.x,
      y: pos.y + 14,
      "text-anchor": "middle",
      fill: node.recommended ? "#047857" : "#b45309",
      "font-size": 11,
      "font-weight": 800,
    });
    benefitEl.textContent = `₹${Number(node.annual_benefit_inr || 0).toLocaleString("en-IN")}/yr`;
    g.appendChild(benefitEl);

    nodeLayer.appendChild(g);
  });

  // Central Citizen node
  const cGroup = create("g", { style: "cursor: pointer;", filter: "url(#node-shadow)" });
  cGroup.addEventListener("click", () => onSelect({ kind: "citizen", data: citizenNode }));
  cGroup.appendChild(
    create("circle", {
      cx,
      cy,
      r: 48,
      fill: "#1d4ed8",
      stroke: "#ffffff",
      "stroke-width": 4,
    })
  );
  const cName = citizenNode.label.length > 14 ? citizenNode.label.slice(0, 13) + "…" : citizenNode.label;
  const cText = create("text", {
    x: cx,
    y: cy - 3,
    "text-anchor": "middle",
    fill: "#ffffff",
    "font-size": 12,
    "font-weight": 800,
  });
  cText.textContent = cName;
  cGroup.appendChild(cText);

  const cSub = create("text", {
    x: cx,
    y: cy + 15,
    "text-anchor": "middle",
    fill: "#dbeafe",
    "font-size": 10,
    "font-weight": 600,
  });
  cSub.textContent = `${citizenNode.age}y · ${citizenNode.area_type}`;
  cGroup.appendChild(cSub);

  nodeLayer.appendChild(cGroup);
  svgEl.appendChild(nodeLayer);

  if (allSchemeNodes.length > schemeNodes.length) {
    const note = create("text", {
      x: 16,
      y: height - 12,
      fill: "#475569",
      "font-size": 11,
      "font-weight": 700,
    });
    note.textContent =
      lang === "kn"
        ? `ಒಟ್ಟು ${allSchemeNodes.length} ಅರ್ಹ ಯೋಜನೆಗಳಲ್ಲಿ ಪ್ರಮುಖ ${schemeNodes.length} ನೋಡ್‌ಗಳನ್ನು ತೋರಿಸಲಾಗಿದೆ ('ಅರ್ಹ ಯೋಜನೆಗಳು' ಟ್ಯಾಬ್‌ನಲ್ಲಿ ಎಲ್ಲವನ್ನೂ ನೋಡಿ)`
        : `Showing top ${schemeNodes.length} of ${allSchemeNodes.length} eligible schemes on graph (open Eligible Schemes tab for all)`;
    svgEl.appendChild(note);
  }
}
