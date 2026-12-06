import { I18N } from "/i18n.js";
import { renderKnowledgeGraph } from "/graph.js";

const LIFE_EVENTS = {
  student: { full_name: "Ramesh Kumar", father_name: "Suresh Gowda", age: 20, annual_income: 140000, gender: "Male", role: "student", area_type: "Rural" },
  senior: { full_name: "Lakshmi Devi", father_name: "Narayana Swamy", age: 68, annual_income: 18000, gender: "Female", role: "senior_citizen", area_type: "Rural" },
  worker: { full_name: "Manjunath S", father_name: "Siddappa", age: 32, annual_income: 150000, gender: "Male", role: "daily_wage_worker", area_type: "Urban" },
  household: { full_name: "Savitha Rao", father_name: "Raghavendra Rao", age: 35, annual_income: 160000, gender: "Female", role: "woman_head", area_type: "Rural" },
  farmer: { full_name: "Basavaraj Patil", father_name: "Mallikarjun Patil", age: 42, annual_income: 180000, gender: "Male", role: "farmer", area_type: "Rural" },
  entrepreneur: { full_name: "Ananya Hegde", father_name: "Prakash Hegde", age: 27, annual_income: 240000, gender: "Female", role: "entrepreneur", area_type: "Urban" },
};

const state = {
  lang: "en",
  simulatedOffline: false,
  schemesCatalog: [],
  evaluation: null,
  documents: [],
  activeDocIndex: -1,
  prediction: null,
  queue: [],
  checkedDocs: {},
  speakingId: null,
  activeTab: "tab-graph",
  subfilter: "OPTIMAL",
  citizen: null,
  editingAppId: null,
  returnTo: null,
  pendingReviewSchemeId: null,
  pendingReviewStatus: "Ready for Review",
  authMode: "login",
};

const DOC_READABLE = {
  aadhaar: { en: "Aadhaar card", kn: "ಆಧಾರ್ ಕಾರ್ಡ್" },
  income_certificate: { en: "Income certificate", kn: "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ" },
  caste_certificate: { en: "Caste certificate", kn: "ಜಾತಿ ಪ್ರಮಾಣಪತ್ರ" },
  marks_card: { en: "Marks card / Study cert", kn: "ಅಂಕಪಟ್ಟಿ / ವ್ಯಾಸಂಗ ಪ್ರಮಾಣಪತ್ರ" },
  age_proof: { en: "Age / Birth proof", kn: "ವಯಸ್ಸಿನ ಪ್ರಮಾಣಪತ್ರ" },
  labour_card: { en: "Labour welfare card", kn: "ಕಾರ್ಮಿಕ ಕಲ್ಯಾಣ ಕಾರ್ಡ್" },
  ration_card: { en: "Ration card", kn: "ರೇಷನ್ ಕಾರ್ಡ್" },
  bank_passbook: { en: "Bank passbook", kn: "ಬ್ಯಾಂಕ್ ಪಾಸ್‌ಬುಕ್" },
};

function getWhereToApplyText(scheme, lang) {
  const area = String(scheme.area_type || "All").toLowerCase();
  if (lang === "kn") {
    return area === "rural"
      ? "ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ಸಾಮಾನ್ಯ ಸೇವಾ ಕೇಂದ್ರ (CSC), ಗ್ರಾಮ ಪಂಚಾಯಿತಿ ಕಚೇರಿ, ಅಥವಾ ಅಧಿಕೃತ ವೆಬ್‌ಸೈಟ್."
      : "ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ / ಸಾಮಾನ್ಯ ಸೇವಾ ಕೇಂದ್ರ (CSC), ಅಥವಾ ಅಧಿಕೃತ ವೆಬ್‌ಸೈಟ್.";
  }
  return area === "rural"
    ? "Nearest Common Service Centre (CSC), Grama One / Gram Panchayat office, or the official website."
    : "Nearest Common Service Centre (CSC), Grama One / Karnataka One center, or the official website.";
}

// ---------------- IndexedDB + localStorage Offline Queue ----------------
const DB_NAME = "yojanagraph_offline_db";
const STORE_NAME = "volunteer_queue";
const LS_QUEUE_KEY = "yojanagraph_queue_backup";
const LS_SCHEMES_KEY = "yojanagraph_schemes_cache";

function openQueueDB() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("IndexedDB unavailable"));
      return;
    }
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME, { keyPath: "local_id" });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function loadQueue() {
  try {
    const db = await openQueueDB();
    const items = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readonly");
      const req = tx.objectStore(STORE_NAME).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => reject(req.error);
    });
    state.queue = items.sort((a, b) => (b.saved_at || "").localeCompare(a.saved_at || ""));
  } catch {
    const raw = localStorage.getItem(LS_QUEUE_KEY);
    state.queue = raw ? JSON.parse(raw) : [];
  }
  renderQueue();
}

async function saveQueueItem(item) {
  try {
    const db = await openQueueDB();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      tx.objectStore(STORE_NAME).put(item);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } catch {
    // Fallback handled below
  }
  state.queue = [item, ...state.queue.filter((q) => q.local_id !== item.local_id)];
  localStorage.setItem(LS_QUEUE_KEY, JSON.stringify(state.queue));
  renderQueue();
}

async function overwriteQueue(items) {
  state.queue = items;
  localStorage.setItem(LS_QUEUE_KEY, JSON.stringify(items));
  try {
    const db = await openQueueDB();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      const store = tx.objectStore(STORE_NAME);
      store.clear();
      items.forEach((it) => store.put(it));
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } catch {
    // localStorage mirror already updated
  }
  renderQueue();
}

// ---------------- Offline Client-Side Fallback Engine ----------------
function evaluateOffline(profile, schemes) {
  const age = Number(profile.age || 0);
  const income = Number(profile.annual_income || 0);
  const gender = String(profile.gender || "All").toLowerCase();
  const role = String(profile.role || "household").toLowerCase();
  const area = String(profile.area_type || "All").toLowerCase();

  const byId = Object.fromEntries(schemes.map((s) => [s.id, s]));
  const adj = Object.fromEntries(schemes.map((s) => [s.id, new Set()]));
  schemes.forEach((s) => {
    (s.mutually_exclusive_with || []).forEach((other) => {
      if (byId[other] && other !== s.id) {
        adj[s.id].add(other);
        adj[other].add(s.id);
      }
    });
  });

  const eligible = [];
  const ineligible = [];
  schemes.forEach((s) => {
    const reasons = [];
    if (s.min_age != null && age < s.min_age) reasons.push(`Age ${age} is below minimum ${s.min_age}`);
    if (s.max_age != null && age > s.max_age) reasons.push(`Age ${age} exceeds maximum ${s.max_age}`);
    if (s.max_income != null && income > s.max_income) reasons.push(`Annual income ₹${income.toLocaleString("en-IN")} exceeds ₹${Number(s.max_income).toLocaleString("en-IN")} ceiling`);
    const sg = String(s.gender || "All").toLowerCase();
    if (sg !== "all" && sg !== gender) reasons.push(`Restricted to ${s.gender} applicants`);
    const roles = (s.role || []).map((r) => r.toLowerCase());
    if (roles.length && !roles.includes("all") && !roles.includes(role)) reasons.push(`Target role is ${(s.role || []).join(", ")}`);
    const sa = String(s.area_type || "All").toLowerCase();
    if (sa !== "all" && sa !== area) reasons.push(`Applicable only to ${s.area_type} areas`);

    if (reasons.length === 0) {
      eligible.push(s);
    } else {
      ineligible.push({
        ...s,
        eligible: false,
        match_reasons: reasons,
        guidance: {
          what_to_do: "Check your supporting certificates or select the matching age/area/role alternative.",
          what_to_do_kn: "ನಿಮ್ಮ ಪ್ರಮಾಣಪತ್ರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಅಥವಾ ನಿಮ್ಮ ವರ್ಗಕ್ಕೆ ಸರಿಹೊಂದುವ ಪರ್ಯಾಯ ಯೋಜನೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
          who_to_contact: "Nearest Grama One / Nadakacheri / Helpline 1902",
        },
      });
    }
  });

  // Connected-component MWIS solver (instant even with 100+ schemes)
  const eligibleIds = new Set(eligible.map((s) => s.id));
  const bestIds = new Set();
  const clustered = [];
  eligible.forEach((s) => {
    const activeNbrs = [...adj[s.id]].filter((nbr) => eligibleIds.has(nbr));
    if (activeNbrs.length === 0) bestIds.add(s.id);
    else clustered.push(s);
  });

  const visited = new Set();
  clustered.forEach((startNode) => {
    if (visited.has(startNode.id)) return;
    const comp = [];
    const stack = [startNode];
    visited.add(startNode.id);
    while (stack.length) {
      const cur = stack.pop();
      comp.push(cur);
      adj[cur.id].forEach((nbrId) => {
        if (eligibleIds.has(nbrId) && !visited.has(nbrId)) {
          visited.add(nbrId);
          stack.push(byId[nbrId]);
        }
      });
    }
    let bestW = -1;
    let bestSub = [];
    function dfs(i, chosen, blocked, w) {
      if (i === comp.length) {
        if (w > bestW) {
          bestW = w;
          bestSub = chosen;
        }
        return;
      }
      const cur = comp[i];
      if (!blocked.has(cur.id)) {
        const nb = new Set(blocked);
        adj[cur.id].forEach((x) => nb.add(x));
        dfs(i + 1, [...chosen, cur.id], nb, w + Number(cur.annual_benefit_inr || 0));
      }
      dfs(i + 1, chosen, blocked, w);
    }
    dfs(0, [], new Set(), 0);
    bestSub.forEach((id) => bestIds.add(id));
  });

  const eligibleAnnotated = eligible.map((s) => ({
    ...s,
    eligible: true,
    recommended: bestIds.has(s.id),
    conflicts_with_eligible: [...adj[s.id]].filter((nbr) => eligible.some((e) => e.id === nbr)),
  }));

  const seenPairs = new Set();
  const conflicts = [];
  eligibleAnnotated.forEach((s) => {
    s.conflicts_with_eligible.forEach((nbr) => {
      const key = [s.id, nbr].sort().join("|");
      if (seenPairs.has(key)) return;
      seenPairs.add(key);
      conflicts.push({
        source: s.id,
        target: nbr,
        source_name: s.name,
        target_name: byId[nbr].name,
        source_name_kn: s.name_kn,
        target_name_kn: byId[nbr].name_kn,
        reason: s.conflict_reason || byId[nbr].conflict_reason || "Mutually exclusive schemes.",
        reason_kn: s.conflict_reason_kn || byId[nbr].conflict_reason_kn || "ಪರಸ್ಪರ ಪ್ರತ್ಯೇಕ ಯೋಜನೆಗಳು.",
        recommended_winner: bestIds.has(s.id) ? s.id : bestIds.has(nbr) ? nbr : null,
      });
    });
  });

  const optimalSchemes = eligibleAnnotated.filter((s) => s.recommended);
  const reqDocs = [];
  optimalSchemes.forEach((s) =>
    (s.required_docs || []).forEach((d) => {
      if (!reqDocs.includes(d)) reqDocs.push(d);
    })
  );

  const nodes = [
    { id: "citizen", type: "citizen", label: profile.full_name || "Citizen", age, area_type: profile.area_type },
    ...eligibleAnnotated.map((s) => ({
      id: s.id,
      type: "scheme",
      label: s.name,
      label_kn: s.name_kn,
      annual_benefit_inr: s.annual_benefit_inr,
      recommended: s.recommended,
      required_docs: s.required_docs,
      portal: s.portal,
      apply_url: s.apply_url,
    })),
  ];
  const edges = [
    ...eligibleAnnotated.map((s) => ({
      id: `e_${s.id}`,
      source: "citizen",
      target: s.id,
      type: s.recommended ? "recommended" : "eligible_alt",
    })),
    ...conflicts.map((c, idx) => ({
      id: `c_${idx}`,
      source: c.source,
      target: c.target,
      type: "conflict",
      reason: c.reason,
      reason_kn: c.reason_kn,
    })),
  ];

  return {
    profile,
    eligible_count: eligibleAnnotated.length,
    optimal_count: optimalSchemes.length,
    eligible_schemes: eligibleAnnotated,
    ineligible_schemes: ineligible,
    optimal_bundle_ids: optimalSchemes.map((s) => s.id),
    conflicts,
    total_annual_benefit_inr: optimalSchemes.reduce((acc, s) => acc + Number(s.annual_benefit_inr || 0), 0),
    required_docs_union: reqDocs,
    graph: { nodes, edges },
    mode: "offline_client_engine",
  };
}

function similarityRatio(a, b) {
  const s1 = a.toLowerCase().replace(/[^a-z0-9 ]/g, " ").trim().split(/\s+/).sort().join(" ");
  const s2 = b.toLowerCase().replace(/[^a-z0-9 ]/g, " ").trim().split(/\s+/).sort().join(" ");
  if (!s1 || !s2) return 0;
  if (s1 === s2) return 100;
  // Simple bigram Dice similarity for offline fallback
  const bigrams = (str) => {
    const arr = [];
    for (let i = 0; i < str.length - 1; i++) arr.push(str.slice(i, i + 2));
    return arr;
  };
  const b1 = bigrams(s1);
  const b2 = bigrams(s2);
  let hits = 0;
  const copy = [...b2];
  b1.forEach((bg) => {
    const idx = copy.indexOf(bg);
    if (idx !== -1) {
      hits++;
      copy.splice(idx, 1);
    }
  });
  return Math.round(((2 * hits) / (b1.length + b2.length || 1)) * 1000) / 10;
}

function predictOffline(profile, documents, requiredDocs, targetSchemes) {
  let score = 100;
  const discrepancies = [];
  const fix_checklist = [];
  const uploadedTypes = new Set(documents.map((d) => String(d.doc_type || "").toLowerCase()));
  const missing = requiredDocs.filter((d) => !uploadedTypes.has(d));

  if (missing.length) {
    score -= Math.min(35, missing.length * 10);
    discrepancies.push({
      severity: "critical",
      title: `Missing ${missing.length} required document(s)`,
      title_kn: `${missing.length} ಅಗತ್ಯ ದಾಖಲೆ(ಗಳು) ಲಭ್ಯವಿಲ್ಲ`,
      detail: `Missing: ${missing.join(", ")}`,
      detail_kn: `ಲಭ್ಯವಿಲ್ಲದ ದಾಖಲೆಗಳು: ${missing.join(", ")}`,
      similarity_score: null,
    });
    missing.forEach((d) =>
      fix_checklist.push({
        priority: "high",
        action: `Upload or obtain ${d}`,
        action_kn: `${d} ದಾಖಲೆ ಪಡೆಯಿರಿ`,
        where_to_fix: "Nadakacheri / Grama One",
      })
    );
  }

  const anchor = String(profile.full_name || "").trim();
  const anchorFather = String(profile.father_name || "").trim();
  documents.forEach((doc) => {
    if (anchorFather && doc.father_name) {
      const fsim = similarityRatio(anchorFather, doc.father_name);
      if (fsim < 75) {
        score -= 20;
        discrepancies.push({
          severity: "critical",
          title: `Father's name mismatch on ${doc.doc_type} (${fsim}% match)`,
          title_kn: `${doc.doc_type} ತಂದೆಯ ಹೆಸರಿನಲ್ಲಿ ಗಂಭೀರ ವ್ಯತ್ಯಾಸ (${fsim}%)`,
          detail: `'${anchorFather}' vs '${doc.father_name}'`,
          detail_kn: `'${anchorFather}' ಮತ್ತು '${doc.father_name}'`,
          similarity_score: fsim,
        });
      } else if (fsim < 98) {
        score -= 10;
        discrepancies.push({
          severity: "warning",
          title: `Father's name variation on ${doc.doc_type} (${fsim}% match)`,
          title_kn: `${doc.doc_type} ತಂದೆಯ ಹೆಸರಿನಲ್ಲಿ ಸಣ್ಣ ವ್ಯತ್ಯಾಸ (${fsim}%)`,
          detail: `'${anchorFather}' vs '${doc.father_name}'`,
          detail_kn: `'${anchorFather}' ಮತ್ತು '${doc.father_name}'`,
          similarity_score: fsim,
        });
      }
    }
    if (anchor && doc.name) {
      const sim = similarityRatio(anchor, doc.name);
      if (sim < 75) {
        score -= 22;
        discrepancies.push({
          severity: "critical",
          title: `Severe name mismatch on ${doc.doc_type} (${sim}% match)`,
          title_kn: `${doc.doc_type} ಹೆಸರಿನಲ್ಲಿ ಗಂಭೀರ ವ್ಯತ್ಯಾಸ (${sim}%)`,
          detail: `'${anchor}' vs '${doc.name}'`,
          detail_kn: `'${anchor}' ಮತ್ತು '${doc.name}'`,
          similarity_score: sim,
        });
        fix_checklist.push({
          priority: "high",
          action: `Correct name on ${doc.doc_type} to '${anchor}'`,
          action_kn: `${doc.doc_type} ನಲ್ಲಿ ಹೆಸರನ್ನು '${anchor}' ಗೆ ಸರಿಪಡಿಸಿ`,
          where_to_fix: "UIDAI / Nadakacheri",
        });
      } else if (sim < 98) {
        score -= 10;
        discrepancies.push({
          severity: "warning",
          title: `Minor name variation on ${doc.doc_type} (${sim}% match)`,
          title_kn: `${doc.doc_type} ಹೆಸರಿನಲ್ಲಿ ಸಣ್ಣ ವ್ಯತ್ಯಾಸ (${sim}%)`,
          detail: `'${anchor}' vs '${doc.name}'`,
          detail_kn: `'${anchor}' ಮತ್ತು '${doc.name}'`,
          similarity_score: sim,
        });
      }
    }
    if (doc.valid_until && new Date(doc.valid_until) < new Date()) {
      score -= 22;
      discrepancies.push({
        severity: "critical",
        title: `${doc.doc_type} expired (${doc.valid_until})`,
        title_kn: `${doc.doc_type} ಅವಧಿ ಮುಗಿದಿದೆ (${doc.valid_until})`,
        detail: "Renew certificate before applying.",
        detail_kn: "ಅರ್ಜಿ ಸಲ್ಲಿಸುವ ಮೊದಲು ನವೀಕರಿಸಿ.",
        similarity_score: null,
      });
    }
    if (doc.annual_income != null) {
      const exceeded = targetSchemes.filter(
        (s) => s.max_income != null && Number(doc.annual_income) > Number(s.max_income)
      );
      if (exceeded.length) {
        score -= 20;
        discrepancies.push({
          severity: "critical",
          title: `Certified income ₹${Number(doc.annual_income).toLocaleString("en-IN")} exceeds limit`,
          title_kn: `ಪ್ರಮಾಣೀಕೃತ ಆದಾಯ ₹${Number(doc.annual_income).toLocaleString("en-IN")} ಮಿತಿ ಮೀರಿದೆ`,
          detail: `Exceeds: ${exceeded.map((s) => s.name).join(", ")}`,
          detail_kn: `ಮೀರಿದ ಯೋಜನೆಗಳು: ${exceeded.map((s) => s.name_kn || s.name).join(", ")}`,
          similarity_score: null,
        });
      }
    }
  });

  score = Math.max(0, Math.min(100, score));
  const all_verified = documents.length > 0 && discrepancies.length === 0 && score === 100;
  const risk_level = score >= 85 && !discrepancies.some((d) => d.severity === "critical") ? "READY" : score >= 55 ? "NEEDS_FIXES" : "HIGH_REJECTION_RISK";
  return {
    all_verified,
    verdict_title: all_verified ? "ALL DOCUMENTS VERIFIED — SAFE TO APPLY ON OFFICIAL PORTAL" : "FIX DOCUMENT MISMATCHES BEFORE APPLYING",
    verdict_title_kn: all_verified ? "ಎಲ್ಲಾ ದಾಖಲೆಗಳು ಸರಿಯಾಗಿವೆ — ಅಧಿಕೃತ ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಅರ್ಜಿ ಸಲ್ಲಿಸಬಹುದು" : "ಅರ್ಜಿ ಸಲ್ಲಿಸುವ ಮೊದಲು ದಾಖಲೆ ವ್ಯತ್ಯಾಸಗಳನ್ನು ಸರಿಪಡಿಸಿ",
    readiness_score: score,
    risk_level,
    discrepancies,
    fix_checklist: fix_checklist.length
      ? fix_checklist
      : [{ priority: "low", action: "All checks passed offline.", action_kn: "ಎಲ್ಲಾ ಪರಿಶೀಲನೆಗಳು ಪೂರ್ಣಗೊಂಡಿವೆ.", where_to_fix: "Seva Sindhu" }],
    fuzzy_engine: "offline_client_fallback",
  };
}

// ---------------- UI Helpers & Rendering ----------------
function isOnline() {
  return navigator.onLine && !state.simulatedOffline;
}

function getFormProfile() {
  return {
    full_name: document.getElementById("full_name").value.trim() || "Citizen",
    father_name: document.getElementById("father_name").value.trim(),
    age: Number(document.getElementById("age").value || 0),
    annual_income: Number(document.getElementById("annual_income").value || 0),
    gender: document.getElementById("gender").value,
    role: document.getElementById("role").value,
    area_type: document.getElementById("area_type").value,
  };
}

function setFormProfile(p) {
  document.getElementById("full_name").value = p.full_name || "Citizen";
  document.getElementById("father_name").value = p.father_name || "";
  document.getElementById("age").value = p.age ?? 25;
  document.getElementById("annual_income").value = p.annual_income ?? 120000;
  document.getElementById("gender").value = p.gender || "Male";
  document.getElementById("role").value = p.role || "household";
  document.getElementById("area_type").value = p.area_type || "Rural";
}

function applyTranslations() {
  const dict = I18N[state.lang];
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (dict[key]) el.textContent = dict[key];
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (dict[key]) el.setAttribute("placeholder", dict[key]);
  });
  updateStep3GatePill();
  updateNetworkBadge();
  if (state.evaluation) renderEvaluation();
  if (state.prediction) renderPrediction();
  renderDocuments();
  renderQueue();
}

function updateStep3GatePill() {
  const dict = I18N[state.lang];
  const lbl = document.getElementById("step-3-label");
  if (!lbl) return;
  const unlocked = Boolean(state.prediction && state.prediction.all_verified);
  lbl.textContent = unlocked ? dict.stepResults : `🔒 ${dict.stepResultsLocked}`;
}

function updateNetworkBadge() {
  const pill = document.getElementById("network-pill");
  const txt = document.getElementById("network-text");
  const simBtn = document.getElementById("sim-offline-btn");
  const dict = I18N[state.lang];
  if (isOnline()) {
    pill.className = "pill online";
    txt.textContent = dict.onlineLabel;
    simBtn.textContent = dict.simOfflineBtn;
  } else {
    pill.className = "pill offline";
    txt.textContent = dict.offlineLabel;
    simBtn.textContent = dict.simOnlineBtn;
  }
}

async function runEvaluation() {
  const profile = getFormProfile();
  let result;
  if (isOnline()) {
    try {
      const resp = await fetch("/api/evaluate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile }),
      });
      if (!resp.ok) throw new Error("API failed");
      result = await resp.json();
    } catch {
      result = evaluateOffline(profile, state.schemesCatalog);
    }
  } else {
    result = evaluateOffline(profile, state.schemesCatalog);
  }
  state.evaluation = result;
  renderEvaluation();
}

function renderEvaluation() {
  const res = state.evaluation;
  if (!res) return;
  const dict = I18N[state.lang];

  document.getElementById("kpi-eligible").textContent = String(res.eligible_count);
  document.getElementById("kpi-benefit").textContent = `₹${Number(res.total_annual_benefit_inr || 0).toLocaleString("en-IN")}`;
  document.getElementById("kpi-conflicts").textContent = String((res.conflicts || []).length);

  const tabElig = document.getElementById("tab-count-eligible");
  const tabInel = document.getElementById("tab-count-ineligible");
  if (tabElig) tabElig.textContent = String(res.eligible_count || 0);
  if (tabInel) tabInel.textContent = String((res.ineligible_schemes || []).length);

  renderKnowledgeGraph(document.getElementById("knowledge-graph"), res.graph, state.lang, (sel) => {
    const box = document.getElementById("graph-inspector");
    if (sel.kind === "citizen") {
      box.innerHTML = `<strong>${sel.data.label}</strong> · Age ${sel.data.age} · ${sel.data.area_type} · Income ₹${Number(sel.data.annual_income || 0).toLocaleString("en-IN")}`;
    } else if (sel.kind === "edge") {
      const reason = state.lang === "kn" && sel.data.reason_kn ? sel.data.reason_kn : sel.data.reason;
      box.innerHTML = `<span class="badge badge-red">Conflict Edge</span> <strong>${sel.data.source} ↔ ${sel.data.target}</strong><br/>${reason}`;
    } else {
      const n = sel.data;
      const title = state.lang === "kn" && n.label_kn ? n.label_kn : n.label;
      const statusBadge = n.recommended
        ? `<span class="badge badge-emerald">${dict.optimalBadge}</span>`
        : `<span class="badge badge-amber">${dict.conflictAltBadge}</span>`;
      const applyLink = n.apply_url
        ? `<div style="margin-top:8px;"><a href="${n.apply_url}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-emerald" style="text-decoration:none;">🌐 ${dict.applyNowBtn} ↗</a></div>`
        : "";
      box.innerHTML = `${statusBadge} <strong>${title}</strong> — ₹${Number(n.annual_benefit_inr).toLocaleString("en-IN")}/yr<br/><span style="color:var(--muted)">Required Docs: ${(n.required_docs || []).join(", ")} · Portal: ${n.portal || "-"}</span>${applyLink}`;
    }
  });

  // Conflicts
  const cWrap = document.getElementById("conflicts-container");
  if (!res.conflicts || res.conflicts.length === 0) {
    cWrap.innerHTML = `<div style="font-size:0.84rem; color:var(--muted);">${dict.noConflicts}</div>`;
  } else {
    cWrap.innerHTML = res.conflicts
      .map((c) => {
        const sName = state.lang === "kn" ? c.source_name_kn : c.source_name;
        const tName = state.lang === "kn" ? c.target_name_kn : c.target_name;
        const reason = state.lang === "kn" ? c.reason_kn : c.reason;
        return `<div class="conflict-banner"><strong>${sName}</strong> ↔ <strong>${tName}</strong><br/><span>${reason}</span></div>`;
      })
      .join("");
  }

  // Populate category filter options from current eligible schemes
  const catFilter = document.getElementById("scheme-category-filter");
  const searchInput = document.getElementById("scheme-search");
  if (catFilter) {
    const prevVal = catFilter.value || "ALL";
    const cats = [...new Set((res.eligible_schemes || []).map((s) => s.category).filter(Boolean))].sort();
    catFilter.innerHTML = `<option value="ALL">${dict.allCategories} (${(res.eligible_schemes || []).length})</option>` +
      cats.map((c) => `<option value="${c}">${c}</option>`).join("");
    catFilter.value = cats.includes(prevVal) ? prevVal : "ALL";
  }

  const activeCat = catFilter ? catFilter.value : "ALL";
  const query = searchInput ? searchInput.value.trim().toLowerCase() : "";

  const allEligible = res.eligible_schemes || [];
  const optCount = allEligible.filter((s) => s.recommended).length;
  const confCount = allEligible.filter((s) => !s.recommended).length;
  const cntOpt = document.getElementById("cnt-optimal");
  const cntConf = document.getElementById("cnt-conflict");
  const cntAll = document.getElementById("cnt-all");
  if (cntOpt) cntOpt.textContent = String(optCount);
  if (cntConf) cntConf.textContent = String(confCount);
  if (cntAll) cntAll.textContent = String(allEligible.length);

  // Schemes cards
  const sWrap = document.getElementById("schemes-container");
  const filteredSchemes = allEligible.filter((s) => {
    if (state.subfilter === "OPTIMAL" && !s.recommended) return false;
    if (state.subfilter === "CONFLICT" && s.recommended) return false;
    if (activeCat !== "ALL" && s.category !== activeCat) return false;
    if (query) {
      const hay = `${s.name} ${s.name_kn || ""} ${s.category} ${s.benefit_summary || ""}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  sWrap.innerHTML = filteredSchemes
    .map((s) => {
      const title = state.lang === "kn" && s.name_kn ? s.name_kn : s.name;
      const summary = state.lang === "kn" && s.benefit_summary_kn ? s.benefit_summary_kn : s.benefit_summary;
      const cls = s.recommended ? "scheme-card recommended" : "scheme-card conflicted";
      const badge = s.recommended
        ? `<span class="badge badge-emerald">${dict.optimalBadge}</span>`
        : `<span class="badge badge-amber">${dict.conflictAltBadge}</span>`;

      const reqDocs = s.required_docs || [];
      const checkedSet = state.checkedDocs[s.id] || {};
      const readyCount = reqDocs.filter((d) => checkedSet[d]).length;
      const pct = reqDocs.length ? Math.round((readyCount / reqDocs.length) * 100) : 100;
      const docsHtml = reqDocs
        .map((d) => {
          const lbl = DOC_READABLE[d]?.[state.lang] || d.replace(/_/g, " ");
          const checkedAttr = checkedSet[d] ? "checked" : "";
          return `
            <label class="doc-carry-item">
              <input type="checkbox" data-carry-scheme="${s.id}" data-carry-doc="${d}" ${checkedAttr} />
              <span>${lbl}</span>
            </label>
          `;
        })
        .join("");

      const whereText = getWhereToApplyText(s, state.lang);
      const isSpeaking = state.speakingId === s.id;
      const directPortalHtml = s.apply_url
        ? `<a href="${s.apply_url}" target="_blank" rel="noopener noreferrer" class="where-apply-url">${s.apply_url}</a>`
        : "";
      const officialBtn = s.apply_url
        ? `<a href="${s.apply_url}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-outline-green" style="width:100%; text-decoration:none;">🌐 ${dict.applyNowBtn} ↗</a>`
        : "";

      return `
        <div class="${cls}">
          <div>
            <div style="display:flex; justify-content:space-between; gap:6px; margin-bottom:6px;">
              ${badge}
              <span class="badge badge-blue">${s.level}</span>
            </div>
            <div style="font-weight:700; font-size:0.92rem;">${title}</div>
            <div style="font-weight:800; color:var(--emerald); margin:4px 0;">₹${Number(s.annual_benefit_inr).toLocaleString("en-IN")}/yr</div>
            <div style="font-size:0.8rem; color:var(--muted);">${summary}</div>

            <hr class="scheme-divider" />
            <div class="scheme-docs-title">📄 ${dict.docsToCarry} (<span id="ready-count-${s.id}">${readyCount}</span>/${reqDocs.length} ${dict.readyWord})</div>
            <div class="doc-progress-track">
              <div id="ready-bar-${s.id}" class="doc-progress-fill" style="width:${pct}%;"></div>
            </div>
            <div>${docsHtml}</div>

            <div class="where-apply-box">
              <div style="font-weight:700; color:var(--text);">📍 ${dict.whereToApply}</div>
              <div>${whereText}</div>
              ${directPortalHtml}
            </div>
          </div>

          <div class="scheme-actions-stack">
            <button class="btn btn-sm btn-primary" data-review-scheme="${s.id}" type="button">✅ Proceed to Application →</button>
            <button class="btn btn-sm btn-listen" data-listen-scheme="${s.id}" type="button">${isSpeaking ? dict.stopListenBtn : dict.listenBtn}</button>
            <button class="btn btn-sm btn-outline-green" data-share-scheme="${s.id}" type="button">${dict.copyShareBtn}</button>
            ${officialBtn}
          </div>
        </div>
      `;
    })
    .join("");

  // Interactive document-to-carry checkboxes
  sWrap.querySelectorAll("[data-carry-scheme]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const sid = cb.getAttribute("data-carry-scheme");
      const docKey = cb.getAttribute("data-carry-doc");
      if (!state.checkedDocs[sid]) state.checkedDocs[sid] = {};
      state.checkedDocs[sid][docKey] = cb.checked;
      const scheme = (res.eligible_schemes || []).find((x) => x.id === sid);
      const total = scheme?.required_docs?.length || 1;
      const count = (scheme?.required_docs || []).filter((d) => state.checkedDocs[sid][d]).length;
      const cntEl = document.getElementById(`ready-count-${sid}`);
      const barEl = document.getElementById(`ready-bar-${sid}`);
      if (cntEl) cntEl.textContent = String(count);
      if (barEl) barEl.style.width = `${Math.round((count / total) * 100)}%`;
    });
  });

  // Review & Prepare Application button (Step 4)
  sWrap.querySelectorAll("[data-review-scheme]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.getAttribute("data-review-scheme");
      await startReviewForScheme(sid, "Ready for Review");
    });
  });

  // Listen (SpeechSynthesis) button
  sWrap.querySelectorAll("[data-listen-scheme]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sid = btn.getAttribute("data-listen-scheme");
      const scheme = (res.eligible_schemes || []).find((x) => x.id === sid);
      if (!scheme) return;
      if (!("speechSynthesis" in window)) {
        alert("Text-to-speech is not supported in this browser.");
        return;
      }
      if (state.speakingId === sid) {
        window.speechSynthesis.cancel();
        state.speakingId = null;
        btn.textContent = dict.listenBtn;
        return;
      }
      window.speechSynthesis.cancel();
      const title = state.lang === "kn" && scheme.name_kn ? scheme.name_kn : scheme.name;
      const summary = state.lang === "kn" && scheme.benefit_summary_kn ? scheme.benefit_summary_kn : scheme.benefit_summary;
      const docs = (scheme.required_docs || []).map((d) => DOC_READABLE[d]?.[state.lang] || d).join(", ");
      const where = getWhereToApplyText(scheme, state.lang);
      const utter = new SpeechSynthesisUtterance(`${title}. ${summary}. ${dict.docsToCarry}: ${docs}. ${dict.whereToApply}: ${where}`);
      utter.lang = state.lang === "kn" ? "kn-IN" : "en-IN";
      state.speakingId = sid;
      btn.textContent = dict.stopListenBtn;
      utter.onend = () => {
        state.speakingId = null;
        btn.textContent = dict.listenBtn;
      };
      window.speechSynthesis.speak(utter);
    });
  });

  // Copy & Share button
  sWrap.querySelectorAll("[data-share-scheme]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.getAttribute("data-share-scheme");
      const scheme = (res.eligible_schemes || []).find((x) => x.id === sid);
      if (!scheme) return;
      const title = state.lang === "kn" && scheme.name_kn ? scheme.name_kn : scheme.name;
      const docs = (scheme.required_docs || []).map((d) => "- " + (DOC_READABLE[d]?.[state.lang] || d)).join("\n");
      const where = getWhereToApplyText(scheme, state.lang);
      const shareText = `${title}\nBenefit: ₹${Number(scheme.annual_benefit_inr).toLocaleString("en-IN")}/yr\n\n${dict.docsToCarry}:\n${docs}\n\n${dict.whereToApply}: ${where}\nOfficial link: ${scheme.apply_url || ""}`;
      try {
        if (navigator.share) {
          await navigator.share({ title, text: shareText, url: scheme.apply_url || undefined });
        } else if (navigator.clipboard) {
          await navigator.clipboard.writeText(shareText);
        }
        const orig = dict.copyShareBtn;
        btn.textContent = dict.copiedMsg;
        setTimeout(() => {
          btn.textContent = orig;
        }, 1600);
      } catch {
        // User cancelled native share sheet
      }
    });
  });

  // Ineligible schemes with actionable guidance & who to contact (rendered cleanly inside Tab 4)
  const inelWrap = document.getElementById("ineligible-container");
  if (inelWrap) {
    const inel = res.ineligible_schemes || [];
    if (inel.length === 0) {
      inelWrap.innerHTML = `<div style="font-size:0.86rem; color:var(--emerald); font-weight:600;">${dict.noDiscrepancies}</div>`;
    } else {
      inelWrap.innerHTML = `
        <div class="scheme-grid">
          ${inel
            .map((s) => {
              const title = state.lang === "kn" && s.name_kn ? s.name_kn : s.name;
              const reasonsArr = state.lang === "kn" && s.match_reasons_kn ? s.match_reasons_kn : s.match_reasons || [];
              const reasonsHtml = reasonsArr.map((r) => `<li>${r}</li>`).join("");
              const todo = state.lang === "kn" && s.guidance?.what_to_do_kn ? s.guidance.what_to_do_kn : s.guidance?.what_to_do || "";
              const contact = state.lang === "kn" && s.guidance?.who_to_contact_kn
                ? s.guidance.who_to_contact_kn
                : s.guidance?.who_to_contact || "Grama One / Helpline 1902";
              return `
                <div class="scheme-card" style="background:#f8fafc; border-color:#cbd5e1;">
                  <div>
                    <div style="display:flex; justify-content:space-between; gap:6px; margin-bottom:6px;">
                      <span class="badge" style="background:#e2e8f0; color:#334155;">${dict.notEligibleBadge}</span>
                      <span class="badge badge-blue">${s.category}</span>
                    </div>
                    <div style="font-weight:700; font-size:0.9rem; margin-bottom:4px;">${title}</div>
                    <ul style="margin:4px 0 8px; padding-left:18px; font-size:0.79rem; color:#b91c1c;">${reasonsHtml}</ul>
                  </div>
                  <div>
                    <div style="font-size:0.79rem; color:var(--text); margin-bottom:5px;"><strong>${dict.whatToDoLbl}</strong> ${todo}</div>
                    <div style="font-size:0.79rem; color:#1e3a8a;"><strong>${dict.whoToContactLbl}</strong> ${contact}</div>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      `;
    }
  }
}

function renderDocuments() {
  const dict = I18N[state.lang];
  const list = document.getElementById("docs-list");
  if (state.documents.length === 0) {
    list.innerHTML = `<div style="font-size:0.84rem; color:var(--muted);">${dict.noDocsYet}</div>`;
    renderEnquiryCard();
    return;
  }
  list.innerHTML = state.documents
    .map(
      (d, idx) => `
      <div class="doc-item" style="${idx === state.activeDocIndex ? "border-color:#2563eb; background:#eff6ff;" : ""}">
        <div style="cursor:pointer; flex:1;" data-inspect-doc="${idx}">
          <strong>${d.doc_type}</strong> · Name: <code>${d.name || "-"}</code>
          ${d.father_name ? ` · Father: <code>${d.father_name}</code>` : ""}
          ${d.annual_income != null && d.annual_income !== "" ? ` · Income: ₹${Number(d.annual_income).toLocaleString("en-IN")}` : ""}
          ${d.valid_until ? ` · Valid Until: ${d.valid_until}` : ""}
          ${d.dob ? ` · DOB: ${d.dob}` : ""}
        </div>
        <button class="btn btn-sm" data-inspect-doc="${idx}" type="button">Inspect</button>
        <button class="btn btn-sm btn-danger" data-remove-doc="${idx}" type="button">✕</button>
      </div>
    `
    )
    .join("");

  list.querySelectorAll("[data-inspect-doc]").forEach((el) => {
    el.addEventListener("click", () => {
      state.activeDocIndex = Number(el.getAttribute("data-inspect-doc"));
      renderDocuments();
    });
  });

  list.querySelectorAll("[data-remove-doc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = Number(btn.getAttribute("data-remove-doc"));
      state.documents.splice(idx, 1);
      if (state.activeDocIndex >= state.documents.length) {
        state.activeDocIndex = state.documents.length - 1;
      }
      renderDocuments();
      if (state.documents.length > 0) await runMismatchPredictor();
    });
  });

  renderEnquiryCard();
}

function fieldMatchBadge(expected, actual) {
  if (!expected || !actual) return `<span class="badge badge-blue">Extracted</span>`;
  const sim = similarityRatio(expected, actual);
  if (sim >= 98) return `<span class="badge badge-emerald">✅ Exact Match</span>`;
  if (sim >= 75) return `<span class="badge badge-amber">⚠️ ${sim}% Match</span>`;
  return `<span class="badge badge-red">❌ ${sim}% Mismatch</span>`;
}

function renderEnquiryCard() {
  const card = document.getElementById("doc-enquiry-card");
  if (!card) return;
  const idx = state.activeDocIndex;
  const doc = idx >= 0 && idx < state.documents.length ? state.documents[idx] : null;
  if (!doc) {
    card.style.display = "none";
    card.innerHTML = "";
    return;
  }

  const profile = getFormProfile();
  const dict = I18N[state.lang];
  const nameBadge = fieldMatchBadge(profile.full_name, doc.name);
  const fatherBadge = fieldMatchBadge(profile.father_name, doc.father_name);
  const incomeMismatch =
    doc.annual_income != null && doc.annual_income !== "" && Math.abs(Number(doc.annual_income) - Number(profile.annual_income || 0)) > 10000;

  card.style.display = "block";
  card.innerHTML = `
    <div class="enquiry-card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
        <strong>🔍 ${dict.enquiryTitle}: ${doc.filename || doc.doc_type}</strong>
        <span class="badge badge-blue">${doc.extraction_mode || "in_memory"}</span>
      </div>
      <div class="enquiry-grid">
        <div class="enquiry-field">
          <label>Document Type</label>
          <select id="enq-doc-type">
            <option value="aadhaar" ${doc.doc_type === "aadhaar" ? "selected" : ""}>Aadhaar Card</option>
            <option value="income_certificate" ${doc.doc_type === "income_certificate" ? "selected" : ""}>Income Certificate</option>
            <option value="caste_certificate" ${doc.doc_type === "caste_certificate" ? "selected" : ""}>Caste Certificate</option>
            <option value="marks_card" ${doc.doc_type === "marks_card" ? "selected" : ""}>Marks Card</option>
            <option value="ration_card" ${doc.doc_type === "ration_card" ? "selected" : ""}>Ration Card</option>
            <option value="bank_passbook" ${doc.doc_type === "bank_passbook" ? "selected" : ""}>Bank Passbook</option>
            <option value="labour_card" ${doc.doc_type === "labour_card" ? "selected" : ""}>Labour Card</option>
            <option value="age_proof" ${doc.doc_type === "age_proof" ? "selected" : ""}>Age Proof</option>
          </select>
        </div>
        <div class="enquiry-field">
          <label>Name on Document ${nameBadge}</label>
          <input id="enq-name" type="text" value="${(doc.name || "").replace(/"/g, "&quot;")}" placeholder="Enter or confirm name" />
        </div>
        <div class="enquiry-field">
          <label>Father's Name ${fatherBadge}</label>
          <input id="enq-father" type="text" value="${(doc.father_name || "").replace(/"/g, "&quot;")}" placeholder="Enter or confirm father's name" />
        </div>
        <div class="enquiry-field">
          <label>DOB (YYYY-MM-DD)</label>
          <input id="enq-dob" type="text" value="${(doc.dob || "").replace(/"/g, "&quot;")}" placeholder="YYYY-MM-DD" />
        </div>
        <div class="enquiry-field">
          <label>Annual Income (₹) ${incomeMismatch ? '<span class="badge badge-red">Differs from intake</span>' : ""}</label>
          <input id="enq-income" type="number" value="${doc.annual_income ?? ""}" placeholder="e.g. 140000" />
        </div>
        <div class="enquiry-field">
          <label>Valid Until (YYYY-MM-DD)</label>
          <input id="enq-valid" type="text" value="${(doc.valid_until || "").replace(/"/g, "&quot;")}" placeholder="YYYY-MM-DD" />
        </div>
      </div>
      ${
        doc.raw_text_preview
          ? `<details style="margin-top:8px; font-size:0.76rem; color:var(--muted);"><summary style="cursor:pointer;">View Masked Text Read From Document</summary><pre style="white-space:pre-wrap; margin:6px 0 0; background:#fff; padding:8px; border-radius:6px; border:1px solid var(--border);">${doc.raw_text_preview.replace(/</g, "&lt;")}</pre></details>`
          : ""
      }
      <div style="margin-top:10px; display:flex; gap:8px; justify-content:flex-end;">
        <button id="enq-save-verify-btn" class="btn btn-sm btn-primary" type="button">Update &amp; Re-Verify Document</button>
      </div>
    </div>
  `;

  document.getElementById("enq-save-verify-btn").addEventListener("click", async () => {
    const incVal = document.getElementById("enq-income").value;
    state.documents[idx] = {
      ...state.documents[idx],
      doc_type: document.getElementById("enq-doc-type").value,
      name: document.getElementById("enq-name").value.trim(),
      father_name: document.getElementById("enq-father").value.trim(),
      dob: document.getElementById("enq-dob").value.trim(),
      annual_income: incVal !== "" ? Number(incVal) : null,
      valid_until: document.getElementById("enq-valid").value.trim(),
    };
    renderDocuments();
    await runMismatchPredictor();
  });
}

async function runMismatchPredictor() {
  if (!document.getElementById("privacy-consent").checked) {
    alert("Please confirm the synthetic/mock data privacy consent checkbox first.");
    return;
  }
  const profile = getFormProfile();
  if (!state.evaluation) await runEvaluation();

  const requiredDocs = state.evaluation?.required_docs_union || [];
  const targetSchemes = (state.evaluation?.eligible_schemes || []).filter((s) => s.recommended);

  let pred;
  if (isOnline()) {
    try {
      const resp = await fetch("/api/predict-mismatch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          profile,
          documents: state.documents,
          required_docs: requiredDocs,
          target_schemes: targetSchemes,
        }),
      });
      if (!resp.ok) throw new Error("API error");
      pred = await resp.json();
    } catch {
      pred = predictOffline(profile, state.documents, requiredDocs, targetSchemes);
    }
  } else {
    pred = predictOffline(profile, state.documents, requiredDocs, targetSchemes);
  }
  state.prediction = pred;
  renderPrediction();
}

function renderPrediction() {
  const pred = state.prediction;
  if (!pred) return;
  const dict = I18N[state.lang];

  document.getElementById("kpi-readiness").textContent = `${pred.readiness_score}%`;
  const tabReady = document.getElementById("tab-badge-ready");
  if (tabReady) tabReady.textContent = `${pred.readiness_score}%`;
  const circle = document.getElementById("readiness-circle");
  circle.textContent = `${pred.readiness_score}%`;
  circle.style.background =
    pred.risk_level === "READY" ? "#059669" : pred.risk_level === "NEEDS_FIXES" ? "#d97706" : "#dc2626";

  document.getElementById("readiness-status").textContent =
    (state.lang === "kn" && pred.verdict_title_kn ? pred.verdict_title_kn : pred.verdict_title) ||
    (pred.risk_level === "READY" ? "READY TO SUBMIT" : "NEEDS FIXES");
  document.getElementById("readiness-meta").textContent = `Engine: ${pred.fuzzy_engine} · In-Memory Only`;

  // Gate official portal apply links directly under verification results
  const gateBox = document.getElementById("apply-gate-box");
  if (gateBox) {
    const optimal = (state.evaluation?.eligible_schemes || []).filter((s) => s.recommended);
    if (pred.all_verified) {
      gateBox.innerHTML = `
        <div style="padding:12px 14px; border-radius:10px; background:#ecfdf5; border:1px solid #6ee7b7;">
          <div style="font-weight:800; color:#065f46; font-size:0.88rem; margin-bottom:8px;">✅ ${dict.gateUnlockedTitle}</div>
          <div style="display:flex; flex-wrap:wrap; gap:8px;">
            ${optimal
              .map(
                (s) =>
                  `<button type="button" data-gate-proceed-scheme="${s.id}" class="btn btn-sm btn-emerald">${state.lang === "kn" && s.name_kn ? s.name_kn : s.name} →</button>`
              )
              .join("")}
          </div>
        </div>
      `;
      gateBox.querySelectorAll("[data-gate-proceed-scheme]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await startReviewForScheme(btn.getAttribute("data-gate-proceed-scheme"), "Ready for Review");
        });
      });
    } else {
      gateBox.innerHTML = `
        <div style="padding:12px 14px; border-radius:10px; background:#fef2f2; border:1px solid #fecaca;">
          <div style="font-weight:700; color:#991b1b; font-size:0.86rem;">🔒 ${dict.gateLockedTitle}</div>
        </div>
      `;
    }
  }
  // Refresh scheme cards so their Apply buttons lock/unlock cleanly
  if (state.evaluation) renderEvaluation();

  const dWrap = document.getElementById("discrepancies-list");
  const intakePreview = document.getElementById("intake-mismatch-preview");
  updateStep3GatePill();

  if (state.documents.length === 0) {
    dWrap.innerHTML = `<div class="discrepancy-item warning">${dict.gateNoDocsSub}</div>`;
    if (intakePreview) {
      intakePreview.innerHTML = `
        <div style="padding:12px 14px; border-radius:10px; background:#fffbeb; border:1px solid #fcd34d; color:#92400e; font-size:0.84rem;">
          <strong>📄 ${dict.gateNoDocsTitle}</strong><br/>
          <span>${dict.gateNoDocsSub}</span>
        </div>
      `;
    }
  } else if (!pred.discrepancies || pred.discrepancies.length === 0) {
    dWrap.innerHTML = `<div class="discrepancy-item" style="background:#ecfdf5; border-color:#a7f3d0;">${dict.noDiscrepancies}</div>`;
    if (intakePreview) {
      intakePreview.innerHTML = `
        <div style="padding:12px 14px; border-radius:10px; background:#ecfdf5; border:1px solid #6ee7b7; color:#065f46; font-size:0.84rem; font-weight:700;">
          ✅ ${dict.gatePassedBanner}
        </div>
      `;
    }
  } else {
    const cardsHtml = pred.discrepancies
      .map((d) => {
        const title = state.lang === "kn" && d.title_kn ? d.title_kn : d.title;
        const detail = state.lang === "kn" && d.detail_kn ? d.detail_kn : d.detail;
        const contact = state.lang === "kn" && d.contact_kn
          ? d.contact_kn
          : d.contact || (state.lang === "kn" ? "ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ನಾಡಕಚೇರಿ / ಸೇವಾ ಸಿಂಧು ಕೇಂದ್ರ" : "Nearest Grama One / Nadakacheri / Seva Sindhu Center");
        const helpline = state.lang === "kn" && d.helpline_kn
          ? d.helpline_kn
          : d.helpline || (state.lang === "kn" ? "1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ) · 1947 (ಆಧಾರ್)" : "1902 (Karnataka Citizen Helpline) · 1947 (UIDAI Aadhaar)");
        return `
          <div class="discrepancy-item ${d.severity}">
            <strong>${title}</strong><br/>
            <span>${detail}</span>
            <div style="margin-top:6px; padding-top:6px; border-top:1px dashed rgba(15,23,42,0.14); font-size:0.79rem;">
              <div><strong>👤 ${dict.contactLbl}</strong> ${contact}</div>
              <div style="color:#1e3a8a; font-weight:700;">📞 ${dict.helplineLbl} ${helpline}</div>
            </div>
          </div>
        `;
      })
      .join("");
    dWrap.innerHTML = cardsHtml;
    if (intakePreview) {
      intakePreview.innerHTML = `
        <div style="padding:12px 14px; border-radius:12px; background:#fef2f2; border:2px solid #f87171; margin-bottom:8px;">
          <div style="font-weight:800; color:#991b1b; font-size:0.9rem; margin-bottom:4px;">
            🚫 ${dict.gateStoppedTitle} (${pred.readiness_score}%)
          </div>
          <div style="font-size:0.81rem; color:#7f1d1d; margin-bottom:10px;">
            ${dict.gateStoppedSub}
          </div>
          ${cardsHtml}
        </div>
      `;
    }
  }

  const cWrap = document.getElementById("checklist-list");
  cWrap.innerHTML = (pred.fix_checklist || [])
    .map((item) => {
      const action = state.lang === "kn" && item.action_kn ? item.action_kn : item.action;
      const helpline = state.lang === "kn" && item.helpline_kn ? item.helpline_kn : item.helpline || "1902";
      return `
        <label class="checklist-item">
          <input type="checkbox" />
          <div>
            <div><strong>${action}</strong></div>
            <div style="font-size:0.76rem; color:var(--muted);">👤 ${dict.contactLbl} ${item.where_to_fix}</div>
            <div style="font-size:0.76rem; color:#1e3a8a; font-weight:700;">📞 ${dict.helplineLbl} ${helpline}</div>
          </div>
        </label>
      `;
    })
    .join("");
}

function renderQueue() {
  document.getElementById("queue-badge").textContent = String(state.queue.length);
  const tabQ = document.getElementById("tab-count-queue");
  if (tabQ) tabQ.textContent = String(state.queue.length);
  const wrap = document.getElementById("queue-container");
  const dict = I18N[state.lang];
  if (state.queue.length === 0) {
    wrap.innerHTML = `<div style="font-size:0.86rem; color:var(--muted);">${dict.queueEmpty}</div>`;
    return;
  }

  wrap.innerHTML = `
    <table class="queue-table">
      <thead>
        <tr>
          <th>Citizen</th>
          <th>Role / Area</th>
          <th>Optimal Benefit</th>
          <th>Readiness</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        ${state.queue
          .map(
            (q) => `
          <tr>
            <td><strong>${q.profile.full_name}</strong><br/><span style="font-size:0.75rem; color:var(--muted);">${new Date(q.saved_at).toLocaleTimeString()}</span></td>
            <td>${q.profile.role} · ${q.profile.area_type}</td>
            <td>₹${Number(q.benefit_inr || 0).toLocaleString("en-IN")}</td>
            <td>${q.readiness_score ?? "--"}%</td>
            <td><span class="badge ${q.synced ? "badge-emerald" : "badge-amber"}">${q.synced ? "Synced & Verified" : "Queued Offline"}</span></td>
          </tr>
        `
          )
          .join("")}
      </tbody>
    </table>
  `;
}

async function loadDemoPreset(kind) {
  let presets;
  if (isOnline()) {
    try {
      const resp = await fetch("/api/demo-presets");
      presets = await resp.json();
    } catch {
      presets = null;
    }
  }
  if (!presets) {
    presets = {
      clean: {
        profile: LIFE_EVENTS.student,
        documents: [
          { doc_type: "aadhaar", name: "Ramesh Kumar", father_name: "Suresh Gowda", dob: "2006-05-14" },
          { doc_type: "income_certificate", name: "Ramesh Kumar", father_name: "Suresh Gowda", annual_income: 140000, valid_until: "2028-12-31" },
          { doc_type: "caste_certificate", name: "Ramesh Kumar", father_name: "Suresh Gowda", valid_until: "2028-12-31" },
          { doc_type: "marks_card", name: "Ramesh Kumar", father_name: "Suresh Gowda", dob: "2006-05-14" },
          { doc_type: "bank_passbook", name: "Ramesh Kumar", father_name: "Suresh Gowda" },
          { doc_type: "ration_card", name: "Ramesh Kumar", father_name: "Suresh Gowda" },
        ],
      },
      mismatch: {
        profile: LIFE_EVENTS.student,
        documents: [
          { doc_type: "aadhaar", name: "Ramesh Kumar", father_name: "Suresh Gowda", dob: "2006-05-14" },
          { doc_type: "income_certificate", name: "Ramesh K", father_name: "Suresh G", annual_income: 285000, valid_until: "2025-03-15" },
          { doc_type: "marks_card", name: "Suresh M", father_name: "Venkatesh Rao", dob: "2003-11-02" },
        ],
      },
    };
  }
  const chosen = presets[kind];
  setFormProfile(chosen.profile);
  state.documents = JSON.parse(JSON.stringify(chosen.documents));
  state.activeDocIndex = state.documents.length > 0 ? 0 : -1;
  renderDocuments();
  await runEvaluation();
  await runMismatchPredictor();
}

async function syncQueuedProfiles() {
  if (!isOnline()) {
    alert("Currently offline. Reconnect or turn off 'Simulate Offline' to sync.");
    return;
  }
  const pending = state.queue.filter((q) => !q.synced);
  if (pending.length === 0) return;

  const resp = await fetch("/api/sync-queue", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items: pending }),
  });
  if (!resp.ok) return;
  const data = await resp.json();
  const byId = Object.fromEntries((data.results || []).map((r) => [r.local_id, r]));
  const updated = state.queue.map((q) =>
    byId[q.local_id]
      ? {
          ...q,
          synced: true,
          benefit_inr: byId[q.local_id].total_annual_benefit_inr,
          readiness_score: byId[q.local_id].readiness_score,
        }
      : q
  );
  await overwriteQueue(updated);
}

function switchScreen(screenId) {
  document.querySelectorAll(".screen").forEach((s) => {
    s.classList.toggle("active", s.id === screenId);
  });
  const order = ["screen-welcome", "screen-intake", "screen-results"];
  const idx = order.indexOf(screenId);
  [1, 2, 3].forEach((n, i) => {
    const pill = document.getElementById(`step-pill-${n}`);
    if (!pill) return;
    pill.classList.toggle("active", i === idx);
    pill.classList.toggle("done", i < idx);
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function updateActiveCitizenSummary() {
  const el = document.getElementById("active-citizen-summary");
  if (!el) return;
  const p = getFormProfile();
  el.textContent = `${p.full_name}${p.father_name ? ` (C/O ${p.father_name})` : ""} · ${p.age} yrs · ₹${Number(p.annual_income).toLocaleString("en-IN")}/yr · ${p.area_type} · ${state.documents.length} doc(s)`;
}

function switchTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll(".hub-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === tabId);
  });
  document.querySelectorAll(".tab-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.id === tabId);
  });
}

// ---------------- Auth, Review & Edit-Return Helpers ----------------
async function refreshAuthState() {
  try {
    const resp = await fetch("/api/auth/me");
    if (resp.ok) {
      const data = await resp.json();
      state.citizen = data.authenticated ? data.citizen : null;
    }
  } catch {
    state.citizen = null;
  }
  const btn = document.getElementById("auth-status-btn");
  if (btn) {
    btn.textContent = state.citizen
      ? `${state.citizen.full_name} (Sign Out)`
      : "Sign In / Profile";
  }
}

function setAuthModalMode(mode) {
  state.authMode = mode;
  const loginTab = document.getElementById("auth-tab-login");
  const regTab = document.getElementById("auth-tab-register");
  const consentWrap = document.getElementById("auth-consent-wrap");
  const consentInput = document.getElementById("modal-data-consent");
  const submitBtn = document.getElementById("auth-submit-btn");
  loginTab?.classList.toggle("btn-primary", mode === "login");
  regTab?.classList.toggle("btn-primary", mode === "register");
  if (consentWrap) consentWrap.style.display = mode === "register" ? "block" : "none";
  if (consentInput) consentInput.required = mode === "register";
  if (submitBtn) submitBtn.textContent = mode === "register" ? "Create Profile & Continue →" : "Sign In & Continue →";
}

function openAuthModal(mode = "login") {
  setAuthModalMode(mode);
  const errEl = document.getElementById("auth-modal-error");
  if (errEl) {
    errEl.style.display = "none";
    errEl.textContent = "";
  }
  document.getElementById("auth-modal")?.classList.add("open");
}

function closeAuthModal() {
  document.getElementById("auth-modal")?.classList.remove("open");
}

async function startReviewForScheme(schemeId, initialStatus = "Ready for Review") {
  if (!schemeId) {
    alert("Please select or evaluate a scheme first.");
    return;
  }
  if (!state.citizen) {
    state.pendingReviewSchemeId = schemeId;
    state.pendingReviewStatus = initialStatus;
    openAuthModal("register");
    return;
  }

  const profile = getFormProfile();
  if (state.editingAppId) {
    const resp = await fetch(`/api/applications/${state.editingAppId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scheme_id: schemeId,
        field_values: profile,
        documents: state.documents,
        status: "Ready for Review",
      }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      alert(err.error || "Could not update application.");
      return;
    }
    const data = await resp.json();
    window.location.href = state.returnTo || data.next_url || data.review_url;
    return;
  }

  const resp = await fetch("/api/applications", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scheme_id: schemeId,
      profile,
      documents: state.documents,
      status: initialStatus,
    }),
  });
  if (resp.status === 401) {
    state.citizen = null;
    state.pendingReviewSchemeId = schemeId;
    state.pendingReviewStatus = initialStatus;
    openAuthModal("login");
    return;
  }
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    alert(err.error || "Could not create application for review.");
    return;
  }
  const data = await resp.json();
  window.location.href = data.next_url || data.proceed_url || data.review_url;
}

async function handleEditReturnQueryParams() {
  const params = new URLSearchParams(window.location.search);
  const appId = params.get("app_id");
  const step = params.get("step");
  const field = params.get("field");
  const returnTo = params.get("return_to");
  if (!appId) return;

  const resp = await fetch(`/api/applications/${appId}`);
  if (!resp.ok) return;
  const data = await resp.json();
  const appRec = data.application;
  if (!appRec) return;

  state.editingAppId = appRec.id;
  state.returnTo = returnTo && returnTo.startsWith("/") && !returnTo.startsWith("//")
    ? returnTo
    : `/review/${appRec.id}`;

  setFormProfile(appRec.field_values || {});
  state.documents = JSON.parse(JSON.stringify(appRec.documents || []));
  state.activeDocIndex = state.documents.length > 0 ? 0 : -1;
  renderDocuments();
  await runEvaluation();
  await runMismatchPredictor();

  const banner = document.getElementById("edit-return-banner");
  const idEl = document.getElementById("edit-return-app-id");
  const cancelLink = document.getElementById("cancel-return-review-link");
  if (banner) banner.style.display = "flex";
  if (idEl) idEl.textContent = String(appRec.id);
  if (cancelLink) cancelLink.href = state.returnTo;

  if (step === "results") {
    updateActiveCitizenSummary();
    switchScreen("screen-results");
    switchTab("tab-schemes");
  } else if (step === "welcome") {
    switchScreen("screen-welcome");
  } else {
    switchScreen("screen-intake");
    if (field) {
      const targetEl = document.getElementById(field);
      if (targetEl) {
        targetEl.closest(".form-field")?.classList.add("highlight-field");
        targetEl.focus();
      }
    }
  }
}

// ---------------- Bootstrapping & Event Listeners ----------------
async function init() {
  await refreshAuthState();
  try {
    const resp = await fetch("/api/schemes");
    const data = await resp.json();
    state.schemesCatalog = data.schemes || [];
    localStorage.setItem(LS_SCHEMES_KEY, JSON.stringify(state.schemesCatalog));
  } catch {
    const cached = localStorage.getItem(LS_SCHEMES_KEY);
    state.schemesCatalog = cached ? JSON.parse(cached) : [];
  }

  await loadQueue();
  updateNetworkBadge();

  window.addEventListener("online", updateNetworkBadge);
  window.addEventListener("offline", updateNetworkBadge);

  document.querySelectorAll(".hub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
  });
  document.querySelectorAll("[data-goto-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.getAttribute("data-goto-tab")));
  });
  document.querySelectorAll("[data-goto-screen]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const target = btn.getAttribute("data-goto-screen");
      if (target === "screen-results") {
        await runEvaluation();
        await runMismatchPredictor();
        if (!state.prediction || !state.prediction.all_verified) {
          switchScreen("screen-intake");
          document.getElementById("intake-mismatch-preview")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          return;
        }
        updateActiveCitizenSummary();
      }
      switchScreen(target);
    });
  });

  // Screen 1: Welcome & Language Picker
  document.getElementById("pick-lang-en")?.addEventListener("click", () => {
    state.lang = "en";
    document.getElementById("pick-lang-en").classList.add("selected");
    document.getElementById("pick-lang-kn").classList.remove("selected");
    applyTranslations();
  });
  document.getElementById("pick-lang-kn")?.addEventListener("click", () => {
    state.lang = "kn";
    document.getElementById("pick-lang-kn").classList.add("selected");
    document.getElementById("pick-lang-en").classList.remove("selected");
    applyTranslations();
  });
  document.getElementById("enter-portal-btn")?.addEventListener("click", () => {
    switchScreen("screen-intake");
  });
  document.getElementById("brand-home-btn")?.addEventListener("click", () => switchScreen("screen-welcome"));
  document.getElementById("back-to-lang-btn")?.addEventListener("click", () => switchScreen("screen-welcome"));
  document.getElementById("edit-intake-btn")?.addEventListener("click", () => switchScreen("screen-intake"));
  document.getElementById("add-more-docs-btn")?.addEventListener("click", () => switchScreen("screen-intake"));

  document.getElementById("submit-all-btn")?.addEventListener("click", async () => {
    await runEvaluation();
    await runMismatchPredictor();
    // STRICT STEP-2 GATE: If no documents uploaded OR any mismatch exists, STOP on Step 2 and show mismatches + contacts!
    if (!state.prediction || !state.prediction.all_verified) {
      switchScreen("screen-intake");
      document.getElementById("intake-mismatch-preview")?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    updateActiveCitizenSummary();
    switchScreen("screen-results");
    switchTab("tab-schemes");
  });

  document.getElementById("jump-queue-tab")?.addEventListener("click", () => {
    updateActiveCitizenSummary();
    switchScreen("screen-results");
    switchTab("tab-queue");
  });

  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.subfilter = btn.getAttribute("data-subfilter");
      document.querySelectorAll(".subtab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.evaluation) renderEvaluation();
    });
  });

  document.getElementById("lang-toggle-btn").addEventListener("click", () => {
    state.lang = state.lang === "en" ? "kn" : "en";
    document.getElementById("pick-lang-en")?.classList.toggle("selected", state.lang === "en");
    document.getElementById("pick-lang-kn")?.classList.toggle("selected", state.lang === "kn");
    applyTranslations();
  });

  document.getElementById("sim-offline-btn").addEventListener("click", () => {
    state.simulatedOffline = !state.simulatedOffline;
    updateNetworkBadge();
  });

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.toggle("active-preset", b === btn));
      const preset = LIFE_EVENTS[btn.getAttribute("data-preset")];
      if (preset) {
        setFormProfile(preset);
        await runEvaluation();
      }
    });
  });

  document.getElementById("intake-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await runEvaluation();
  });

  document.getElementById("scheme-search")?.addEventListener("input", () => {
    if (state.evaluation) renderEvaluation();
  });
  document.getElementById("scheme-category-filter")?.addEventListener("change", () => {
    if (state.evaluation) renderEvaluation();
  });

  document.getElementById("load-clean-btn").addEventListener("click", () => loadDemoPreset("clean"));
  document.getElementById("load-mismatch-btn").addEventListener("click", () => loadDemoPreset("mismatch"));
  document.getElementById("run-mismatch-btn").addEventListener("click", runMismatchPredictor);

  document.getElementById("add-manual-doc-btn").addEventListener("click", () => {
    const panel = document.getElementById("manual-doc-form");
    panel.style.display = panel.style.display === "none" ? "block" : "none";
  });

  document.getElementById("confirm-manual-doc-btn").addEventListener("click", async () => {
    const incomeVal = document.getElementById("m-doc-income").value;
    state.documents.push({
      doc_type: document.getElementById("m-doc-type").value,
      name: document.getElementById("m-doc-name").value.trim(),
      father_name: document.getElementById("m-doc-father").value.trim(),
      dob: document.getElementById("m-doc-dob").value.trim(),
      annual_income: incomeVal ? Number(incomeVal) : null,
      valid_until: document.getElementById("m-doc-valid").value.trim(),
      extraction_mode: "manual_mock",
    });
    state.activeDocIndex = state.documents.length - 1;
    renderDocuments();
    document.getElementById("manual-doc-form").style.display = "none";
    await runMismatchPredictor();
  });

  function renderOcrConfirmationCard(upload, extraction) {
    const box = document.getElementById("ocr-review-box");
    if (!box) return;
    const fields = extraction.fields || {};
    const fieldSpecs = [
      ["name", "Name"],
      ["father_name", "Father's Name"],
      ["dob", "Date of Birth"],
      ["income_amount", "Income Amount (₹)"],
      ["issue_date", "Issue Date"],
      ["expiry_date", "Expiry Date"],
      ["certificate_type", "Certificate Type"],
      ["category", "Category"],
    ];

    const badgeFor = (f) => {
      if (!f || !f.value) return `<span class="badge" style="background:#e2e8f0;color:#475569;">Not found (left empty)</span>`;
      if (f.confidence_level === "high") return `<span class="badge badge-emerald">${f.confidence}% conf</span>`;
      if (f.confidence_level === "medium") return `<span class="badge badge-blue">${f.confidence}% conf</span>`;
      return `<span class="badge badge-amber">Low conf (${f.confidence}%) — check</span>`;
    };

    box.style.display = "block";
    box.innerHTML = `
      <div class="enquiry-card" style="border:2px solid #2563eb; background:#eff6ff;">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px;">
          <strong>OCR Extracted Fields — ${upload.original_filename}</strong>
          <span class="badge badge-blue">${extraction.languages_used || "eng+kan"}</span>
        </div>
        ${extraction.is_blurry ? `<div class="discrepancy-item warning" style="margin-bottom:8px;"><strong>Low image sharpness / blurry photo detected.</strong> Please check and correct every field carefully.</div>` : ""}
        ${extraction.aadhaar_discarded ? `<div class="discrepancy-item warning" style="margin-bottom:8px;">An Aadhaar-like number was detected and discarded for privacy.</div>` : ""}
        <div class="enquiry-grid">
          ${fieldSpecs
            .map(([key, title]) => {
              const meta = fields[key] || { value: "", confidence: 0, confidence_level: "missing" };
              const safeVal = String(meta.value || "").replace(/"/g, "&quot;");
              return `
                <div class="enquiry-field">
                  <label>Please check and correct: ${title} ${badgeFor(meta)}</label>
                  <input id="ocr-field-${key}" type="text" value="${safeVal}" placeholder="Leave empty if not on document" />
                </div>
              `;
            })
            .join("")}
        </div>
        <div style="margin-top:10px; display:flex; justify-content:flex-end; gap:8px;">
          <button id="ocr-discard-btn" type="button" class="btn btn-sm">Cancel</button>
          <button id="ocr-confirm-use-btn" type="button" class="btn btn-sm btn-primary">Confirm Extracted Fields &amp; Use →</button>
        </div>
      </div>
    `;

    document.getElementById("ocr-discard-btn")?.addEventListener("click", () => {
      box.style.display = "none";
      box.innerHTML = "";
    });

    document.getElementById("ocr-confirm-use-btn")?.addEventListener("click", async () => {
      const confirmedPayload = {};
      fieldSpecs.forEach(([key]) => {
        confirmedPayload[key] = document.getElementById(`ocr-field-${key}`)?.value?.trim() || "";
      });
      const resp = await fetch(`/api/uploads/${upload.id}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirmed: true,
          fields: confirmedPayload,
          application_id: state.editingAppId || null,
        }),
      });
      const resData = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        alert(resData.error || "Failed to confirm extracted fields.");
        return;
      }
      state.documents.push(resData.confirmed_document);
      state.activeDocIndex = state.documents.length - 1;
      box.style.display = "none";
      box.innerHTML = "";
      renderDocuments();
      await runMismatchPredictor();
    });
  }

  async function handleUploadedFiles(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;
    const statusEl = document.getElementById("upload-status");
    const docTypeHint = document.getElementById("upload-doc-type")?.value || "auto";
    const keepFile = Boolean(document.getElementById("keep-uploaded-file")?.checked);
    statusEl.textContent = `Processing ${files.length} document(s)...`;

    for (const file of files) {
      const lower = file.name.toLowerCase();
      const isOcrEligible = /\.(png|jpe?g|pdf)$/.test(lower);
      if (isOnline() && state.citizen && isOcrEligible) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("keep_file", keepFile ? "true" : "false");
        if (state.editingAppId) fd.append("application_id", String(state.editingAppId));
        const resp = await fetch("/api/uploads/extract", { method: "POST", body: fd });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          statusEl.textContent = data.error || "Upload failed.";
          return;
        }
        statusEl.textContent = `OCR complete (${data.upload.file_deleted ? "file deleted after extraction" : "kept privately"}). Please check and correct below before confirming.`;
        renderOcrConfirmationCard(data.upload, data.extraction);
        return;
      } else if (isOnline()) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("doc_type", docTypeHint);
        const resp = await fetch("/api/parse-document", { method: "POST", body: fd });
        if (resp.ok) {
          const parsed = await resp.json();
          state.documents.push(parsed);
        }
      } else {
        const text = await file.text();
        state.documents.push({
          filename: file.name,
          doc_type: docTypeHint !== "auto" ? docTypeHint : file.name.toLowerCase().includes("income") ? "income_certificate" : "aadhaar",
          name: (text.match(/name\s*[:=-]\s*([^\r\n]+)/i) || [])[1] || getFormProfile().full_name,
          father_name: (text.match(/father(?:'s)?\s*name\s*[:=-]\s*([^\r\n]+)/i) || [])[1] || "",
          extraction_mode: "offline_text_fallback",
        });
      }
    }

    state.activeDocIndex = state.documents.length - 1;
    statusEl.textContent = `Processed ${files.length} document(s) strictly in memory (zero files saved).`;
    renderDocuments();
    await runMismatchPredictor();
  }

  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("doc-file-input");
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", async (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    await handleUploadedFiles(e.dataTransfer.files);
  });

  fileInput.addEventListener("change", async (e) => {
    await handleUploadedFiles(e.target.files);
    e.target.value = "";
  });

  document.getElementById("save-queue-btn").addEventListener("click", async () => {
    if (!state.evaluation) await runEvaluation();
    const item = {
      local_id: `yg_${Date.now()}`,
      saved_at: new Date().toISOString(),
      profile: getFormProfile(),
      documents: state.documents,
      benefit_inr: state.evaluation?.total_annual_benefit_inr || 0,
      readiness_score: state.prediction?.readiness_score ?? null,
      synced: false,
    };
    await saveQueueItem(item);
  });

  document.getElementById("sync-now-btn").addEventListener("click", syncQueuedProfiles);
  document.getElementById("clear-synced-btn").addEventListener("click", async () => {
    await overwriteQueue(state.queue.filter((q) => !q.synced));
  });

  document.getElementById("review-draft-btn")?.addEventListener("click", async () => {
    if (!state.evaluation) await runEvaluation();
    const optimalId = state.evaluation?.optimal_bundle_ids?.[0]
      || state.evaluation?.eligible_schemes?.[0]?.id
      || state.schemesCatalog?.[0]?.id;
    await startReviewForScheme(optimalId, "Ready for Review");
  });

  document.getElementById("save-return-review-btn")?.addEventListener("click", async () => {
    if (!state.editingAppId) return;
    const resp = await fetch(`/api/applications/${state.editingAppId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        field_values: getFormProfile(),
        documents: state.documents,
        status: "Ready for Review",
      }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      alert(err.error || "Failed to save changes.");
      return;
    }
    const data = await resp.json();
    window.location.href = state.returnTo || data.review_url;
  });

  document.getElementById("auth-status-btn")?.addEventListener("click", async () => {
    if (state.citizen) {
      await fetch("/api/auth/logout", { method: "POST" });
      await refreshAuthState();
    } else {
      openAuthModal("login");
    }
  });
  document.getElementById("auth-modal-close")?.addEventListener("click", closeAuthModal);
  document.getElementById("auth-tab-login")?.addEventListener("click", () => setAuthModalMode("login"));
  document.getElementById("auth-tab-register")?.addEventListener("click", () => setAuthModalMode("register"));
  document.getElementById("auth-modal-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("auth-modal-error");
    const username = document.getElementById("auth-username").value.trim();
    const password = document.getElementById("auth-password").value;
    const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
    const body = state.authMode === "register"
      ? {
          username,
          password,
          data_consent: document.getElementById("modal-data-consent").checked,
          profile: getFormProfile(),
        }
      : { username, password };

    const resp = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      if (errEl) {
        errEl.style.display = "block";
        errEl.textContent = data.error || "Authentication failed.";
      }
      return;
    }
    state.citizen = data.citizen;
    await refreshAuthState();
    closeAuthModal();
    if (state.pendingReviewSchemeId) {
      const sid = state.pendingReviewSchemeId;
      const st = state.pendingReviewStatus || "Ready for Review";
      state.pendingReviewSchemeId = null;
      await startReviewForScheme(sid, st);
    }
  });

  // Initial evaluation on load
  if (state.citizen && state.documents.length === 0) {
    try {
      const vaultResp = await fetch("/api/profile-documents");
      if (vaultResp.ok) {
        const vaultData = await vaultResp.json();
        const saved = (vaultData.documents || []).map((it) => it.data).filter(Boolean);
        if (saved.length > 0) {
          state.documents = saved;
          state.activeDocIndex = 0;
        }
      }
    } catch {
      // ignore offline
    }
  }
  await runEvaluation();
  renderDocuments();
  if (state.documents.length > 0) await runMismatchPredictor();
  updateStep3GatePill();
  updateActiveCitizenSummary();
  await handleEditReturnQueryParams();
  if (new URLSearchParams(window.location.search).get("from") === "documents") {
    switchScreen("screen-intake");
  }
}

init();
