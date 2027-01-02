import { escapeHtml, getCsrfToken, loadJsonStorage, saveJsonStorage } from "./utils.js";
import { applySheetPartials } from "./partial_updates.js";

function updateItemEffectCounter(counter, value) {
  const { counterUrl, effectSource, effectIds } = counter.dataset;
  const matches = (url, source, ids) => (
    url === counterUrl && source === effectSource && ids === effectIds
  );
  const update = (root) => {
    root.querySelectorAll("[data-item-effect-counter], [data-item-effect-counter-value]").forEach((element) => {
      if (!matches(element.dataset.counterUrl, element.dataset.effectSource, element.dataset.effectIds)) return;
      if (element.hasAttribute("data-item-effect-counter-value")) {
        element.textContent = String(value);
        element.setAttribute("aria-label", `${element.title}: ${value}`);
        return;
      }
      element.querySelector("output").textContent = String(value);
      element.querySelectorAll("button").forEach((button) => {
        const bound = button.dataset.counterDelta === "-1" ? element.dataset.counterMin : element.dataset.counterMax;
        button.disabled = element.dataset.counterReadOnly === "1" || effectSource === "preview" || bound !== "" && (
          button.dataset.counterDelta === "-1" ? value <= Number(bound) : value >= Number(bound)
        );
      });
    });
    root.querySelectorAll("[data-tooltip]").forEach((target) => {
      const text = target.getAttribute("data-tooltip");
      if (!text.includes("[[EFFECTCOUNTER:")) return;
      target.setAttribute("data-tooltip", text.replace(
        /\[\[EFFECTCOUNTER:([^;\]]+);([^;\]]+);([0-9,]+);(-?\d+);(-?\d*);(-?\d*)\]\]/g,
        (marker, url, source, ids, previous, min, max) => matches(url, source, ids)
          ? `[[EFFECTCOUNTER:${url};${source};${ids};${value};${min};${max}]]` : marker,
      ));
    });
    root.querySelectorAll("template").forEach((template) => update(template.content));
  };
  update(document);
}

function parseTableRow(line) {
  const trimmed = String(line || "").trim();
  if (!trimmed.includes("|")) {
    return [];
  }
  const content = trimmed.replace(/^\|/, "").replace(/\|$/, "");
  const cells = [];
  let current = "";
  let escaped = false;

  for (const char of content) {
    if (escaped) {
      current += char;
      escaped = false;
      continue;
    }
    if (char === "\\") {
      escaped = true;
      continue;
    }
    if (char === "|") {
      cells.push(current.trim());
      current = "";
      continue;
    }
    current += char;
  }

  if (escaped) {
    current += "\\";
  }
  cells.push(current.trim());
  return cells;
}

function isTableDividerRow(row) {
  return row.length > 0 && row.every((cell) => /^:?-+:?$/.test(cell));
}

function isHorizontalRuleLine(line) {
  return /^\s*-{3,}\s*$/.test(String(line || ""));
}

function parseQualityLine(line) {
  const match = String(line || "").trim().match(/^\[\[QUALITY:(.+?)\|(.+?)\]\]$/);
  if (!match) {
    return null;
  }
  return { label: match[1].trim(), color: match[2].trim() };
}

function parseStatusLine(line) {
  const match = String(line || "").trim().match(/^\[\[STATUS:(.+?)\|(.+?)\]\]$/);
  if (!match) {
    return null;
  }
  return { label: match[1].trim(), color: match[2].trim() };
}

function parseLanguageLine(line) {
  const match = String(line || "").trim().match(/^\[\[LANGUAGE:(.*?)\|(\d+)\|([01])\]\]$/);
  if (!match) {
    return null;
  }
  return {
    name: match[1].trim(),
    level: Math.max(0, Math.min(3, Number.parseInt(match[2], 10) || 0)),
    canWrite: match[3] === "1",
  };
}

function renderLanguageMarkup(language) {
  const labels = ["R", "G", "F", "L/S"];
  const dots = [
    language.level >= 1,
    language.level >= 2,
    language.level >= 3,
    language.canWrite,
  ];
  const labelMarkup = labels
    .map((label) => `<span>${label}</span>`)
    .join("");
  const dotMarkup = dots
    .map((filled) => `<span class="tooltip_language_dot${filled ? " is-filled" : ""}"></span>`)
    .join("");
  return (
    `<div class="tooltip_language" aria-label="${escapeHtml(language.name)}">`
    + `<strong class="tooltip_language__name">${escapeHtml(language.name)}</strong>`
    + '<span class="tooltip_language__scale" aria-hidden="true">'
    + `<span class="tooltip_language__labels">${labelMarkup}</span>`
    + `<span class="tooltip_language__dots">${dotMarkup}</span>`
    + "</span></div>"
  );
}

function parseLessonQuoteBlock(lines, startIndex) {
  if (String(lines[startIndex] || "").trim() !== "[[LESSONQUOTE]]") {
    return null;
  }
  const quoteLines = [];
  let speaker = "";
  let rowIndex = startIndex + 1;
  while (rowIndex < lines.length) {
    const line = String(lines[rowIndex] || "");
    const trimmed = line.trim();
    if (trimmed === "[[/LESSONQUOTE]]") {
      return {
        quote: quoteLines.join("\n").trim(),
        speaker,
        nextIndex: rowIndex + 1,
      };
    }
    const speakerMatch = trimmed.match(/^\[\[SPEAKER:(.*)\]\]$/);
    if (speakerMatch) {
      speaker = speakerMatch[1].trim();
    } else {
      quoteLines.push(line);
    }
    rowIndex += 1;
  }
  return null;
}

function renderLessonQuoteMarkup(quoteBlock) {
  const safeQuote = escapeHtml(quoteBlock.quote || "").replace(/\n/g, "<br>");
  const safeSpeaker = escapeHtml(quoteBlock.speaker || "");
  if (!safeQuote) {
    return "";
  }
  return (
    '<blockquote class="tooltip_lesson_quote">'
    + `<p class="tooltip_lesson_quote__text">&ldquo;${safeQuote}&rdquo;</p>`
    + (safeSpeaker ? `<footer class="tooltip_lesson_quote__speaker">&ndash; ${safeSpeaker}</footer>` : "")
    + "</blockquote>"
  );
}

function parseSpellAttributeChartLine(line) {
  const match = String(line || "").trim().match(/^\[\[SPELLATTR:(.*?)\]\]$/);
  if (!match) {
    return null;
  }
  const entries = match[1].split(";")
    .map((part) => {
      const [rawLabel, rawCount] = String(part || "").split("=");
      const label = String(rawLabel || "").trim();
      const count = Number.parseInt(String(rawCount || "0").trim(), 10);
      return {
        label,
        count: Number.isNaN(count) ? 0 : Math.max(0, count),
      };
    })
    .filter((entry) => entry.label);
  return entries.length ? entries : null;
}

function parseSourceSymbolLine(line) {
  const match = String(line || "").trim().match(/^\[\[SOURCESYMBOL:(.*?)\]\]$/);
  if (!match) {
    return null;
  }
  const parts = String(match[1] || "").split("|");
  const symbol = String(parts[0] || "").trim();
  const image = String(parts[1] || "").trim();
  const secondarySymbols = String(parts[2] || "")
    .split(";")
    .map((value) => value.trim());
  const secondaryImages = String(parts[3] || "")
    .split(";")
    .map((value) => value.trim());
  const secondary = Array.from({ length: Math.max(secondarySymbols.length, secondaryImages.length) })
    .map((_, index) => ({
      symbol: secondarySymbols[index] || "",
      image: secondaryImages[index] || "",
    }))
    .filter((entry) => entry.symbol || entry.image);
  if (!symbol && !image && !secondary.length) {
    return null;
  }
  return { symbol, image, secondary };
}

function parseRuneLine(line) {
  const match = String(line || "").trim().match(/^\[\[RUNE:(.*?)\|(.*?)\|(.*?)\]\]$/);
  if (!match) {
    return null;
  }
  return {
    name: match[1].trim(),
    description: match[2].trim(),
    image: match[3].trim(),
  };
}

function parseRuneSocketLine(line) {
  const match = String(line || "").trim().match(/^\[\[RUNESOCKET:(.*?)::(.*?)\]\]$/);
  if (!match) {
    return null;
  }
  return {
    name: match[1].trim(),
    image: match[2].trim(),
  };
}

function parseRuneInline(line) {
  const match = String(line || "").trim().match(/^\[\[RUNEINLINE:(.+?)\|(.*?)\|(.*?)\]\]$/);
  if (!match) {
    const legacyMatch = String(line || "").trim().match(/^\[\[RUNEINLINE:(.+?)\|(.*)\]\]$/);
    if (!legacyMatch) {
      return null;
    }
    return {
      name: legacyMatch[1].trim(),
      description: legacyMatch[2].trim(),
      image: "",
    };
  }
  return {
    name: match[1].trim(),
    description: match[2].trim(),
    image: match[3].trim(),
  };
}

function normalizeUnicodeFraction(value) {
  const raw = String(value || "").trim().replace(",", ".");
  const decimalMatch = raw.match(/^(\d+)(?:\.(\d+))$/);
  const fractionMatch = raw.match(/^(\d+)\/(\d+)$/);
  let whole = 0;
  let numerator = 0;
  let denominator = 1;
  if (decimalMatch) {
    const decimals = decimalMatch[2];
    whole = Number.parseInt(decimalMatch[1], 10);
    numerator = Number.parseInt(decimals, 10);
    denominator = 10 ** decimals.length;
  } else if (fractionMatch) {
    numerator = Number.parseInt(fractionMatch[1], 10);
    denominator = Number.parseInt(fractionMatch[2], 10);
  } else {
    return value;
  }
  const gcd = (a, b) => (b ? gcd(b, a % b) : Math.abs(a));
  const divisor = gcd(numerator, denominator);
  numerator /= divisor;
  denominator /= divisor;
  const unicodeFraction = new Map([
    ["1/2", "\u00bd"], ["1/3", "\u2153"], ["2/3", "\u2154"],
    ["1/4", "\u00bc"], ["3/4", "\u00be"], ["1/5", "\u2155"],
    ["2/5", "\u2156"], ["3/5", "\u2157"], ["4/5", "\u2158"],
    ["1/6", "\u2159"], ["5/6", "\u215a"], ["1/7", "\u2150"],
    ["1/8", "\u215b"], ["3/8", "\u215c"], ["5/8", "\u215d"],
    ["7/8", "\u215e"], ["1/9", "\u2151"], ["1/10", "\u2152"],
  ]).get(`${numerator}/${denominator}`);
  if (!unicodeFraction) {
    return value;
  }
  return whole ? `${whole}${unicodeFraction}` : unicodeFraction;
}

export function renderInlineMarkdown(text) {
  let html = escapeHtml(String(text || ""));
  html = html.replace(/\[\[BR\]\]/g, "<br>");
  html = html.replace(
    /\[\[EFFECTCOUNTER:([^;\]]+);([^;\]]+);([0-9,]+);(-?\d+);(-?\d*);(-?\d*)\]\]/g,
    (_match, url, source, ids, value, min, max) => (
      `<span class="tooltip_effect_counter" data-item-effect-counter `
      + `data-counter-url="${escapeHtml(url)}" data-effect-source="${escapeHtml(source)}" `
      + `data-effect-ids="${ids}" data-counter-min="${min}" data-counter-max="${max}">`
      + `<button type="button" data-counter-delta="1" aria-label="Zähler erhöhen"${source === "preview" || max !== "" && Number(value) >= Number(max) ? " disabled" : ""}></button>`
      + `<output aria-live="polite">${value}</output>`
      + `<button type="button" data-counter-delta="-1" aria-label="Zähler verringern"${source === "preview" || min !== "" && Number(value) <= Number(min) ? " disabled" : ""}></button></span>`
    ),
  );
  html = html.replace(
    /\[\[EFFECTTOGGLE:([^;\]]+);([^;\]]+);([0-9,]+);([01])(?:;([01]))?\]\]/g,
    (_match, url, source, ids, active, inverted = "0") => {
      const isActive = active === "1";
      const label = isActive ? "Effekt deaktivieren" : "Effekt aktivieren";
      return (
        `<button type="button" class="tooltip_effect_toggle${isActive ? " is-active" : ""}" `
        + `data-item-effect-toggle data-effect-toggle-url="${escapeHtml(url)}" `
        + `data-effect-source="${escapeHtml(source)}" data-effect-ids="${escapeHtml(ids)}" `
        + `data-effect-toggle-inverted="${inverted === "1" ? "1" : "0"}" `
        + `data-effect-active="${isActive ? "1" : "0"}" aria-pressed="${isActive ? "true" : "false"}" `
        + `aria-label="${label}" title="${label}"><span aria-hidden="true"></span></button>`
      );
    },
  );
  html = html.replace(
    /\[\[EFFECTIDENTIFY:([^;\]]+);([^;\]]+);([0-9,]+);([01])\]\]/g,
    (_match, url, source, ids, identified) => {
      const isIdentified = identified === "1";
      const label = isIdentified ? "Effekt vor Spielern verbergen" : "Effekt für Spieler freigeben";
      return (
        `<button type="button" class="tooltip_effect_identify${isIdentified ? " is-identified" : ""}" `
        + `data-item-effect-identification data-effect-identification-url="${escapeHtml(url)}" `
        + `data-effect-source="${escapeHtml(source)}" data-effect-ids="${escapeHtml(ids)}" `
        + `data-effect-identified="${isIdentified ? "1" : "0"}" aria-pressed="${isIdentified ? "true" : "false"}" `
        + `aria-label="${label}" title="${label}"></button>`
      );
    },
  );
  html = html.replace(
    /\[\[INACTIVERACE:(.+?)\]\]/g,
    '<span class="tooltip_effect_inactive_race">$1</span>',
  );
  html = html.replace(/\[\[EMPTY\]\]/g, "&nbsp;");
  html = html.replace(/\[\[RUNEINLINE:(.+?)\|(.*?)\|(.*?)\]\]/g, (_match, name, description, image) => {
    const safeName = escapeHtml(String(name || "").trim() || "Rune");
    const safeDescription = escapeHtml(String(description || "").trim());
    const safeImage = escapeHtml(String(image || "").trim());
    const imageHtml = safeImage
      ? `<img class="tooltip_rune_inline_image" src="${safeImage}" alt="">`
      : '<span class="tooltip_rune_inline_image tooltip_rune_inline_image--placeholder" aria-hidden="true"></span>';
    const copyHtml = safeDescription
      ? `<span class="tooltip_rune_inline_name"><strong>${safeName} &middot;</strong> ${safeDescription}</span>`
      : `<span class="tooltip_rune_inline_name"><strong>${safeName}</strong></span>`;
    const wrapperClass = safeImage ? "tooltip_rune_inline" : "tooltip_rune_inline tooltip_rune_inline--no-image";
    return `<span class="${wrapperClass}">${imageHtml}${copyHtml}</span>`;
  });
  html = html.replace(/\[\[RUNEINLINE:(.+?)\|(.*)\]\]/g, (_match, name, description) => {
    const safeName = escapeHtml(String(name || "").trim() || "Rune");
    const safeDescription = escapeHtml(String(description || "").trim());
    const copyHtml = safeDescription
      ? `<span class="tooltip_rune_inline_name"><strong>${safeName} &middot;</strong> ${safeDescription}</span>`
      : `<span class="tooltip_rune_inline_name"><strong>${safeName}</strong></span>`;
    return `<span class="tooltip_rune_inline tooltip_rune_inline--no-image"><span class="tooltip_rune_inline_image tooltip_rune_inline_image--placeholder" aria-hidden="true"></span>${copyHtml}</span>`;
  });
  html = html.replace(
    /\[\[QUALITY:(.+?)\|(.+?)\]\]/g,
    '<span class="tooltip_quality_badge" style="--tooltip-quality-color: $2;">$1</span>',
  );
  html = html.replace(
    /\[\[STATUS:(.+?)\|(.+?)\]\]/g,
    '<span class="tooltip_status_badge" style="--tooltip-status-color: $2;">$1</span>',
  );
  html = html.replace(/\[\[MANA:(.+?)\]\]/g, (_match, value) => {
    const safeValue = escapeHtml(String(normalizeUnicodeFraction(value) || "").trim());
    const compactClass = safeValue.length > 1 ? " tooltip_mana--compact" : "";
    return `<span class="tooltip_mana${compactClass}" aria-label="${safeValue} farbloses Mana"><span class="tooltip_mana__value">${safeValue}</span></span>`;
  });
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  html = html.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");
  html = html.replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");
  html = html.replace(/\[\[SUB:(.+?)\]\]/g, '<span class="tooltip_sub">$1</span>');
  return renderTooltipFractions(html);
}

function renderTooltipFractions(html) {
  const unicodeFractions = new Map([
    ["1/2", "½"],
    ["1/3", "⅓"],
    ["2/3", "⅔"],
    ["1/4", "¼"],
    ["3/4", "¾"],
    ["1/5", "⅕"],
    ["2/5", "⅖"],
    ["3/5", "⅗"],
    ["4/5", "⅘"],
    ["1/6", "⅙"],
    ["5/6", "⅚"],
    ["1/7", "⅐"],
    ["1/8", "⅛"],
    ["3/8", "⅜"],
    ["5/8", "⅝"],
    ["7/8", "⅞"],
    ["1/9", "⅑"],
    ["1/10", "⅒"],
  ]);
  [
    ["1/2", "\u00bd"], ["1/3", "\u2153"], ["2/3", "\u2154"],
    ["1/4", "\u00bc"], ["3/4", "\u00be"], ["1/5", "\u2155"],
    ["2/5", "\u2156"], ["3/5", "\u2157"], ["4/5", "\u2158"],
    ["1/6", "\u2159"], ["5/6", "\u215a"], ["1/7", "\u2150"],
    ["1/8", "\u215b"], ["3/8", "\u215c"], ["5/8", "\u215d"],
    ["7/8", "\u215e"], ["1/9", "\u2151"], ["1/10", "\u2152"],
  ].forEach(([rawFraction, glyph]) => unicodeFractions.set(rawFraction, glyph));
  return String(html || "").split(/(<[^>]+>)/g).map((segment) => {
    if (segment.startsWith("<") && segment.endsWith(">")) {
      return segment;
    }
    return segment.replace(
      /(^|[^\w])([0-9]{1,2})\/([0-9]{1,2})(?=$|[^\w])/g,
      (_match, prefix, numerator, denominator) => {
        const rawFraction = `${numerator}/${denominator}`;
        const unicodeFraction = unicodeFractions.get(rawFraction);
        if (unicodeFraction) {
          return `${prefix}${unicodeFraction}`;
        }
        return (
          `${prefix}<span class="tooltip_fraction" aria-label="${rawFraction}">`
          + `<span class="tooltip_fraction__num">${numerator}</span>`
          + `<span class="tooltip_fraction__den">${denominator}</span>`
          + "</span>"
        );
      },
    );
  }).join("");
}

function renderRuneMarkup(runes) {
  return `<div class="tooltip_rune_list">${runes.map((rune) => {
    const imageHtml = rune.image
      ? `<img class="tooltip_rune_image" src="${escapeHtml(rune.image)}" alt="">`
      : '<span class="tooltip_rune_image tooltip_rune_image--placeholder" aria-hidden="true"></span>';
    return `<div class="tooltip_rune_row">${imageHtml}<div class="tooltip_rune_name">${escapeHtml(rune.name || "Rune")}</div></div>`;
  }).join("")}</div>`;
}

function renderRuneSocketMarkup(runes) {
  return `<div class="tooltip_rune_sockets">${runes.map((rune) => {
    const safeName = escapeHtml(rune.name || "");
    const imageHtml = rune.image
      ? `<img class="tooltip_rune_socket_image" src="${escapeHtml(rune.image)}" alt="">`
      : '<span class="tooltip_rune_socket_image tooltip_rune_socket_image--placeholder" aria-hidden="true"></span>';
    return `<div class="tooltip_rune_socket"${safeName ? ` title="${safeName}"` : ""}>${imageHtml}</div>`;
  }).join("")}</div>`;
}

function renderSpellAttributeChartMarkup(entries) {
  const maxCount = Math.max(1, ...entries.map((entry) => entry.count));
  const bars = entries.map((entry) => {
    const height = entry.count > 0 ? Math.max(12, Math.round((entry.count / maxCount) * 100)) : 0;
    const title = `${entry.label}: ${entry.count}`;
    return `
      <span class="tooltip_spell_attr_bar" title="${escapeHtml(title)}" aria-label="${escapeHtml(title)}">
        <span class="tooltip_spell_attr_bar__track" aria-hidden="true">
          <span class="tooltip_spell_attr_bar__fill" style="--spell-attr-height: ${height}%;"></span>
        </span>
        <span class="tooltip_spell_attr_bar__label">${escapeHtml(entry.label)}</span>
      </span>
    `;
  }).join("");
  return `<div class="tooltip_spell_attr_chart" role="img" aria-label="Praegende Eigenschaften nach Haeufigkeit">${bars}</div>`;
}

function buildSpellAttributeRadarMarkup(target) {
  const entries = parseSpellAttributeChartLine(
    target.getAttribute("data-tooltip-spell-attribute-chart"),
  );
  if (!entries || entries.length < 3 || !entries.some((entry) => entry.count > 0)) {
    return "";
  }

  const centerX = 180;
  const centerY = 122;
  const radius = 84;
  const labelRadius = 108;
  const maxCount = Math.max(1, ...entries.map((entry) => entry.count));
  const coordinate = (index, distance) => {
    const angle = (-Math.PI / 2) + ((Math.PI * 2 * index) / entries.length);
    return {
      x: centerX + (Math.cos(angle) * distance),
      y: centerY + (Math.sin(angle) * distance),
    };
  };
  const polygonPoints = (distanceForEntry) => entries
    .map((entry, index) => {
      const position = coordinate(index, distanceForEntry(entry));
      return `${position.x.toFixed(1)},${position.y.toFixed(1)}`;
    })
    .join(" ");
  const rings = [0.25, 0.5, 0.75, 1]
    .map((share) => `<polygon class="tooltip-radar__grid" points="${polygonPoints(() => radius * share)}"></polygon>`)
    .join("");
  const axes = entries.map((_entry, index) => {
    const outer = coordinate(index, radius);
    return `<line class="tooltip-radar__axis" x1="${centerX}" y1="${centerY}" x2="${outer.x.toFixed(1)}" y2="${outer.y.toFixed(1)}"></line>`;
  }).join("");
  const values = polygonPoints((entry) => radius * (entry.count / maxCount));
  const labels = entries.map((entry, index) => {
    const position = coordinate(index, labelRadius);
    const anchor = position.x < centerX - 8 ? "end" : (position.x > centerX + 8 ? "start" : "middle");
    return `<text class="tooltip-radar__label" x="${position.x.toFixed(1)}" y="${position.y.toFixed(1)}" text-anchor="${anchor}">${escapeHtml(entry.label)} ${entry.count}</text>`;
  }).join("");
  const summary = entries.map((entry) => `${entry.label} ${entry.count}`).join(", ");

  return `
    <section class="floating-tooltip-card__section floating-tooltip-card__section--radar">
      <h4 class="floating-tooltip-card__section_title">Verteilung der Zauberattribute</h4>
      <svg class="tooltip-radar" viewBox="0 0 360 250" role="img" aria-label="${escapeHtml(summary)}">
        ${rings}${axes}
        <polygon class="tooltip-radar__values" points="${values}"></polygon>
        ${labels}
      </svg>
    </section>
  `;
}

function renderSourceSymbolMarkup(source) {
  const imageHtml = source.image
    ? `<img class="tooltip_source_symbol__image" src="${escapeHtml(source.image)}" alt="">`
    : escapeHtml(source.symbol || "");
  const secondaryCount = Math.min(6, Math.max(0, source.secondary?.length || 0));
  const secondary = source.secondary?.length
    ? `<span class="tooltip_source_symbol__secondary_list">${source.secondary.map((entry) => {
      const secondaryHtml = entry.image
        ? `<img class="tooltip_source_symbol__secondary_image" src="${escapeHtml(entry.image)}" alt="">`
        : escapeHtml(entry.symbol || "");
      return `<span class="tooltip_source_symbol__secondary">${secondaryHtml}</span>`;
    }).join("")}</span>`
    : "";
  return `<span class="tooltip_source_symbol${secondary ? ` tooltip_source_symbol--paired tooltip_source_symbol--secondary-count-${secondaryCount}` : ""}" aria-hidden="true"><span class="tooltip_source_symbol__primary">${imageHtml}</span>${secondary}</span>`;
}

function isEffectTableRow(row) {
  if (!Array.isArray(row) || row.length < 2) {
    return false;
  }
  const label = String(row[0] || "").trim();
  return label === "Effekt" || label === "Effekte" || label === "" || label === "[[EMPTY]]";
}

function isRuneTableRow(row) {
  if (!Array.isArray(row) || row.length < 2) {
    return false;
  }
  const label = String(row[0] || "").trim();
  return label === "Rune" || label === "Runen" || Boolean(parseRuneInline(row[1]));
}

function startsStructuredBlock(line, nextLine = "") {
  const trimmed = String(line || "").trim();
  if (!trimmed) {
    return false;
  }
  if (
    parseQualityLine(trimmed)
    || parseStatusLine(trimmed)
    || parseSourceSymbolLine(trimmed)
    || parseSpellAttributeChartLine(trimmed)
    || parseRuneLine(trimmed)
    || parseRuneSocketLine(trimmed)
  ) {
    return true;
  }
  if (/^\s*[-*]\s+/.test(trimmed) || /^\s*>/.test(trimmed)) {
    return true;
  }
  if (isHorizontalRuleLine(trimmed)) {
    return true;
  }
  const header = parseTableRow(trimmed);
  const divider = parseTableRow(nextLine);
  return header.length > 0 && header.length === divider.length && isTableDividerRow(divider);
}

export function renderTooltipMarkup(rawText) {
  const text = String(rawText || "").trim();
  if (!text) {
    return "";
  }

  const lines = text.split("\n");
  const chunks = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quoteLines = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s*> ?/, ""));
        index += 1;
      }
      const speakerMatch = quoteLines.at(-1)?.match(/^\s*—\s+(.+)$/);
      if (speakerMatch) {
        quoteLines.pop();
      }
      const speaker = speakerMatch
        ? `<footer class="tooltip_lesson_quote__speaker">— ${renderInlineMarkdown(speakerMatch[1])}</footer>`
        : "";
      chunks.push(`<blockquote class="tooltip_lesson_quote tooltip_markdown_quote">${renderTooltipMarkup(quoteLines.join("\n"))}${speaker}</blockquote>`);
      continue;
    }

    const qualityMeta = parseQualityLine(line);
    if (qualityMeta) {
      chunks.push(
        `<p class="tooltip_quality_line"><span class="tooltip_quality_badge" style="--tooltip-quality-color: ${escapeHtml(qualityMeta.color)};">${escapeHtml(qualityMeta.label)}</span></p>`,
      );
      index += 1;
      continue;
    }

    const statusMeta = parseStatusLine(line);
    if (statusMeta) {
      chunks.push(
        `<p class="tooltip_status_line"><span class="tooltip_status_badge" style="--tooltip-status-color: ${escapeHtml(statusMeta.color)};">${escapeHtml(statusMeta.label)}</span></p>`,
      );
      index += 1;
      continue;
    }

    const languageMeta = parseLanguageLine(line);
    if (languageMeta) {
      chunks.push(renderLanguageMarkup(languageMeta));
      index += 1;
      continue;
    }

    const sourceSymbol = parseSourceSymbolLine(line);
    if (sourceSymbol) {
      chunks.push(renderSourceSymbolMarkup(sourceSymbol));
      index += 1;
      continue;
    }

    const spellAttributeChart = parseSpellAttributeChartLine(line);
    if (spellAttributeChart) {
      chunks.push(renderSpellAttributeChartMarkup(spellAttributeChart));
      index += 1;
      continue;
    }

    const lessonQuote = parseLessonQuoteBlock(lines, index);
    if (lessonQuote) {
      const quoteMarkup = renderLessonQuoteMarkup(lessonQuote);
      if (quoteMarkup) {
        chunks.push(quoteMarkup);
      }
      index = lessonQuote.nextIndex;
      continue;
    }

    const runeMeta = parseRuneLine(line);
    if (runeMeta) {
      const runeRows = [];
      let rowIndex = index;
      while (rowIndex < lines.length) {
        const runeRow = parseRuneLine(lines[rowIndex]);
        if (!runeRow) {
          break;
        }
        runeRows.push(runeRow);
        rowIndex += 1;
      }
      chunks.push(renderRuneMarkup(runeRows));
      index = rowIndex;
      continue;
    }

    const runeSocketMeta = parseRuneSocketLine(line);
    if (runeSocketMeta) {
      const runeSockets = [];
      let rowIndex = index;
      while (rowIndex < lines.length) {
        const runeSocketRow = parseRuneSocketLine(lines[rowIndex]);
        if (!runeSocketRow) {
          break;
        }
        runeSockets.push(runeSocketRow);
        rowIndex += 1;
      }
      chunks.push(renderRuneSocketMarkup(runeSockets));
      index = rowIndex;
      continue;
    }

    const header = parseTableRow(line);
    const divider = index + 1 < lines.length ? parseTableRow(lines[index + 1]) : [];
    if (header.length > 0 && header.length === divider.length && isTableDividerRow(divider)) {
      let rowIndex = index + 2;
      const bodyRows = [];
      while (rowIndex < lines.length) {
        const row = parseTableRow(lines[rowIndex]);
        if (!row.length || row.length !== header.length) {
          break;
        }
        bodyRows.push(row);
        rowIndex += 1;
      }

      const tableClasses = ["tooltip_markdown_table"];
      if (header.length === 2 && String(header[1] || "").trim() === "Wert") {
        tableClasses.push("tooltip_value_table");
      }
      if (
        header.length === 2
        && String(header[0] || "").trim() === "Mod."
        && String(header[1] || "").trim() === "Bedingung"
      ) {
        tableClasses.push("tooltip_conditional_modifiers");
      }
      let tableHtml = tableClasses.length
        ? `<table class="${tableClasses.join(" ")}"><thead><tr>`
        : "<table><thead><tr>";
      header.forEach((cell) => {
        tableHtml += `<th>${escapeHtml(cell)}</th>`;
      });
      tableHtml += "</tr></thead>";
        if (bodyRows.length) {
          tableHtml += "<tbody>";
          bodyRows.forEach((row) => {
            const rowClasses = [];
            if (isEffectTableRow(row)) {
              rowClasses.push("tooltip_effect_row");
            } else if (isRuneTableRow(row)) {
              rowClasses.push("tooltip_rune_comment_row");
            }
            if (row.some((cell) => String(cell || "").includes("[[INACTIVERACE:"))) {
              rowClasses.push("has-inactive-race-effect");
            }
            tableHtml += rowClasses.length ? `<tr class="${rowClasses.join(" ")}">` : "<tr>";
            row.forEach((cell) => {
              tableHtml += `<td>${renderInlineMarkdown(cell)}</td>`;
            });
            tableHtml += "</tr>";
          });
        tableHtml += "</tbody>";
      }
      tableHtml += "</table>";
      chunks.push(tableHtml);
      index = rowIndex;
      continue;
    }

    if (isHorizontalRuleLine(line)) {
      chunks.push('<hr class="tooltip_decorative_rule">');
      index += 1;
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const listItems = [];
      let listIndex = index;
      while (listIndex < lines.length && /^\s*[-*]\s+/.test(lines[listIndex])) {
        listItems.push(lines[listIndex].replace(/^\s*[-*]\s+/, ""));
        listIndex += 1;
      }
      chunks.push(
        `<ul>${listItems.map((item) => `<li>${renderInlineMarkdown(item)}</li>`).join("")}</ul>`,
      );
      index = listIndex;
      continue;
    }

    const paragraphLines = [];
    let rowIndex = index;
    while (rowIndex < lines.length) {
      const currentLine = lines[rowIndex];
      const nextLine = rowIndex + 1 < lines.length ? lines[rowIndex + 1] : "";
      if (rowIndex > index && startsStructuredBlock(currentLine, nextLine)) {
        break;
      }
      if (!String(currentLine).trim()) {
        paragraphLines.push("");
      } else {
        paragraphLines.push(renderInlineMarkdown(currentLine));
      }
      rowIndex += 1;
    }
    chunks.push(`<p>${paragraphLines.join("<br>")}</p>`);
    index = rowIndex;
  }

  return chunks.join("");
}

function splitTooltipMarkup(markup) {
  const template = document.createElement("template");
  template.innerHTML = String(markup || "").trim();
  const children = Array.from(template.content.childNodes).filter((node) => (
    node.nodeType === Node.ELEMENT_NODE
    || (node.nodeType === Node.TEXT_NODE && String(node.textContent || "").trim())
  ));
  const firstTableIndex = children.findIndex((node) => node instanceof HTMLElement && node.tagName === "TABLE");
  if (firstTableIndex === -1) {
    return { leadHtml: "", extraHtml: markup };
  }
  const toHtml = (nodes) => nodes.map((node) => {
    if (node instanceof HTMLElement) {
      return node.outerHTML;
    }
    return escapeHtml(String(node.textContent || ""));
  }).join("");
  return {
    leadHtml: toHtml(children.slice(0, firstTableIndex + 1)),
    extraHtml: toHtml(children.slice(firstTableIndex + 1)),
  };
}

function normalizeInlineText(value) {
  return String(value || "").replace(/\s+/g, " ").trim();
}

function createTooltipCardTableMarkup(table, rows, { includeHead = true } = {}) {
  if (!(table instanceof HTMLTableElement) || !Array.isArray(rows) || !rows.length) {
    return "";
  }
  const headHtml = includeHead && table.tHead ? table.tHead.outerHTML : "";
  const bodyHtml = `<tbody>${rows.map((row) => row.outerHTML).join("")}</tbody>`;
  return `<table>${headHtml}${bodyHtml}</table>`;
}

function normalizeTooltipSectionRows(rows, sectionLabel) {
  return rows.map((row, index) => {
    const clone = row.cloneNode(true);
    if (sectionLabel === "Runen") {
      clone.classList.add("tooltip_rune_comment_row");
    }
    const hasInactiveRaceEffect = Boolean(clone.querySelector(".tooltip_effect_inactive_race"));
    if (hasInactiveRaceEffect) {
      clone.classList.add("has-inactive-race-effect");
    }
    const firstCell = clone.cells[0];
    const secondCell = clone.cells[1];
    const firstCellText = normalizeInlineText(firstCell?.textContent || "");
    const toggle = clone.querySelector("[data-item-effect-toggle]");
    if (firstCellText === "[[WEAPON_SYMBOL]]" && secondCell) {
      const detail = normalizeInlineText(secondCell.textContent);
      const separator = detail.indexOf(" ");
      if (separator > 0) {
        firstCell.innerHTML = `<strong>${escapeHtml(detail.slice(0, separator))}</strong>`;
        secondCell.innerHTML = renderInlineMarkdown(detail.slice(separator + 1));
        clone.classList.add("tooltip_effect_row");
        return clone;
      }
    }
    if (
      firstCell
      && (
        firstCellText === normalizeInlineText(sectionLabel)
        || firstCellText === "Effekt"
        || firstCellText === "[[WEAPON_SYMBOL]]"
      )
      && (index === 0 || firstCellText === "[[WEAPON_SYMBOL]]")
    ) {
      firstCell.innerHTML = "&nbsp;";
    }
    if (secondCell && toggle instanceof HTMLElement) {
      toggle.remove();
      secondCell.prepend(toggle);
    }
    return clone;
  });
}

function buildTooltipCardSections(markup, { includeExtraSections = true, hasSources = false } = {}) {
  const template = document.createElement("template");
  template.innerHTML = String(markup || "").trim();
  const table = template.content.querySelector("table");
  if (!(table instanceof HTMLTableElement) || !(table.tBodies[0] instanceof HTMLTableSectionElement)) {
    return splitTooltipMarkup(markup);
  }

  const topRows = [];
  const weaponSymbolRows = [];
  const effectRows = [];
  const runeRows = [];
  const substanceRows = [];
  let substanceSource = "";
  let activeSection = "";
  Array.from(table.tBodies[0].rows).forEach((row) => {
    const label = normalizeInlineText(row.cells[0]?.textContent || "");
    if (label.startsWith("[[SUBSTANCE]] ")) {
      const substanceRow = row.cloneNode(true);
      substanceRow.cells[0].textContent = label.slice("[[SUBSTANCE]] ".length);
      if (substanceRow.cells[0].textContent === "Quelle") {
        substanceSource = substanceRow.cells[1]?.innerHTML || "";
        return;
      }
      substanceRows.push(substanceRow);
      return;
    }
    if (label === "[[WEAPON_SYMBOL]]") {
      activeSection = "weapon_symbols";
      weaponSymbolRows.push(row.cloneNode(true));
      return;
    }
    if (label === "Effekt" || label === "Effekte") {
      activeSection = "effects";
    
      // Eine reine Effekt-Markerzeile nicht selbst anzeigen.
      // Enthält sie bereits einen Effekt, bleibt sie erhalten.
      const detail = normalizeInlineText(row.cells[1]?.textContent || "");
    
      if (detail) {
        const effectRow = row.cloneNode(true);
        effectRow.classList.add("tooltip_effect_row");
        effectRows.push(effectRow);
      }
    
      return;
    }
    
    if (label === "Rune" || label === "Runen") {
      activeSection = "runes";
      runeRows.push(row.cloneNode(true));
      return;
    }
    
    // Sobald der Effektbereich begonnen hat, gehören auch Zeilen
    // mit einem Pipe-Label in der linken Spalte weiterhin dorthin.
    if (activeSection === "effects") {
      const effectRow = row.cloneNode(true);
      effectRow.classList.add("tooltip_effect_row");
      effectRows.push(effectRow);
      return;
    }
    
    if (!label && activeSection === "runes") {
      runeRows.push(row.cloneNode(true));
      return;
    }
    if (!label && activeSection === "runes") {
      runeRows.push(row.cloneNode(true));
      return;
    }
    activeSection = "";
    topRows.push(row.cloneNode(true));
  });

  const extras = [];
  const normalizedWeaponSymbolRows = normalizeTooltipSectionRows(weaponSymbolRows, "[[WEAPON_SYMBOL]]");
  const normalizedEffectRows = normalizeTooltipSectionRows(effectRows, "Effekte");
  normalizedEffectRows.forEach((row) => {
    if (row.cells[0]) row.cells[0].lang = "de";
  });
  const normalizedRuneRows = normalizeTooltipSectionRows(runeRows, "Runen");
  if (includeExtraSections) {
    const substanceMarkup = createTooltipCardTableMarkup(table, substanceRows, { includeHead: false });
    if (substanceMarkup) {
      extras.push(`
        <section class="floating-tooltip-card__section floating-tooltip-card__section--substance">
          <h4 class="floating-tooltip-card__section_title">Substanzdaten</h4>
          <div class="floating-tooltip-card__section_body">${substanceMarkup}</div>
        </section>
      `);
    }
    const weaponSymbolMarkup = createTooltipCardTableMarkup(table, normalizedWeaponSymbolRows, { includeHead: false });
    if (weaponSymbolMarkup) {
      extras.push(`
        <section class="floating-tooltip-card__section">
          <div class="floating-tooltip-card__section_body">${weaponSymbolMarkup}</div>
        </section>
      `);
    }
    const effectMarkup = createTooltipCardTableMarkup(table, normalizedEffectRows, { includeHead: false });
    if (effectMarkup) {
      extras.push(`
        <section class="floating-tooltip-card__section">
          <h4 class="floating-tooltip-card__section_title">Effekte</h4>
          <div class="floating-tooltip-card__section_body">${effectMarkup}</div>
        </section>
      `);
    }
    const runeMarkup = createTooltipCardTableMarkup(table, normalizedRuneRows, { includeHead: false });
    if (runeMarkup) {
      extras.push(`
        <section class="floating-tooltip-card__section">
          <h4 class="floating-tooltip-card__section_title">Runen</h4>
          <div class="floating-tooltip-card__section_body">${runeMarkup}</div>
        </section>
      `);
    }
  }

  Array.from(template.content.childNodes).forEach((node) => {
    if (node === table) {
      return;
    }
    if (node instanceof HTMLElement) {
      extras.push(node.outerHTML);
      return;
    }
    if (node.nodeType === Node.TEXT_NODE && String(node.textContent || "").trim()) {
      extras.push(`<p>${escapeHtml(String(node.textContent || "").trim())}</p>`);
    }
  });

  if (includeExtraSections && substanceSource && !hasSources) {
    extras.push(`<small class="floating-tooltip-card__source" aria-label="Quelle">${substanceSource}</small>`);
  }

  return {
    leadHtml: createTooltipCardTableMarkup(table, topRows),
    extraHtml: extras.join(""),
  };
}

function cardSources(target) {
  return target?.querySelector(":scope > template[data-card-sources]")?.innerHTML || "";
}

function buildTooltipCardMarkup({
  itemTarget,
  title,
  subtitle,
  image,
  accent,
  bodyMarkup,
  effectMarkup = "",
  weaknessMarkup = "",
  includeExtraSections = true,
  disclosureControls = false,
  headerImage = false,
  radarMarkup = "",
}) {
  const markers = itemTarget?.querySelector("template[data-item-card-template]")
    ?.content.querySelectorAll(".floating-tooltip-card__homebrew, .floating-tooltip-card__cp");
  const sources = cardSources(itemTarget);
  let { leadHtml, extraHtml } = buildTooltipCardSections(bodyMarkup, {
    includeExtraSections, hasSources: Boolean(sources),
  });
  const hasExplicitPowerSections = Boolean(effectMarkup || weaknessMarkup);
  if (hasExplicitPowerSections) {
    const powerSections = [];
    if (effectMarkup) {
      powerSections.push(`
        <section class="floating-tooltip-card__section floating-tooltip-card__section--vampire-effect">
          <h4 class="floating-tooltip-card__section_title">Effekt</h4>
          <div class="floating-tooltip-card__section_body">${effectMarkup}</div>
        </section>
      `);
    }
    if (weaknessMarkup) {
      powerSections.push(`
        <section class="floating-tooltip-card__section floating-tooltip-card__section--vampire-weakness">
          <h4 class="floating-tooltip-card__section_title">Schw&auml;che</h4>
          <div class="floating-tooltip-card__section_body">${weaknessMarkup}</div>
        </section>
      `);
    }
    leadHtml = "";
    extraHtml = powerSections.join("");
  }
  const isSpellCard = !includeExtraSections && image;
  const safeTitle = escapeHtml(title || "Details");
  const normalizedSubtitle = isSpellCard
    ? String(subtitle || "").replace(/\s+[IVXLCDM]+$/i, "").trim()
    : String(subtitle || "");
  const safeSubtitle = escapeHtml(normalizedSubtitle);
  const safeImage = escapeHtml(image || "");
  const safeAccent = escapeHtml(accent || "");
  const hasHeaderImage = (isSpellCard || headerImage) && safeImage;
  const headerMediaHtml = hasHeaderImage
    ? `<div class="floating-tooltip-card__media floating-tooltip-card__media--header"><img class="floating-tooltip-card__image" src="${safeImage}" alt=""></div>`
    : "";
  const mediaHtml = (safeImage || disclosureControls)
    && !hasHeaderImage
    ? `<div class="floating-tooltip-card__media">${safeImage ? `<img class="floating-tooltip-card__image" src="${safeImage}" alt="">` : ""}</div>`
    : "";
  const detailsMarkup = hasExplicitPowerSections ? "" : leadHtml;
  const contentHtml = mediaHtml || detailsMarkup
    ? `
      <div class="floating-tooltip-card__content${mediaHtml ? " has-media" : ""}">
        ${mediaHtml}
        ${detailsMarkup ? `<div class="floating-tooltip-card__details">${detailsMarkup}</div>` : ""}
      </div>
    `
    : "";
  return `
    <div class="floating-tooltip-card__frame"${safeAccent ? ` style="--tooltip-card-accent: ${safeAccent};"` : ""}>
      <div class="floating-tooltip-card__header${headerMediaHtml ? " has-header-media" : ""}" data-tooltip-card-drag-handle>
        ${headerMediaHtml}
        <div class="floating-tooltip-card__heading">
          <h3 class="floating-tooltip-card__title">${safeTitle}</h3>
          ${safeSubtitle ? `<p class="floating-tooltip-card__subtitle">${safeSubtitle}</p>` : ""}
        </div>
        <button type="button" class="floating-tooltip-card__close" data-tooltip-card-close aria-label="Details schließen">x</button>
      </div>
      ${contentHtml}
      ${Array.from(markers || [], marker => marker.outerHTML).join("")}
      ${(extraHtml || radarMarkup) ? `<section class="floating-tooltip-card__lore">${extraHtml}${radarMarkup}</section>` : ""}
      ${sources}
    </div>
  `;
}

function itemDisclosureUrlFromTarget(target) {
  const explicitUrl = String(target.getAttribute("data-tooltip-disclosure-url") || "").trim();
  if (explicitUrl) {
    return explicitUrl;
  }
  const revealUrl = String(target.getAttribute("data-tooltip-reveal-url") || "").trim();
  if (revealUrl) {
    return revealUrl.replace(/\/reveal-all\/?$/, "/disclosure/");
  }
  const hideUrl = String(target.getAttribute("data-tooltip-hide-url") || "").trim();
  if (hideUrl) {
    return hideUrl.replace(/\/hide-all\/?$/, "/disclosure/");
  }
  return "";
}

function fieldIsRevealedForTooltip(target, fieldKey) {
  const hiddenFields = String(target.getAttribute("data-tooltip-hidden-fields") || "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  return !hiddenFields.includes(fieldKey);
}

function createDisclosureLockButton({ url, fieldKey, revealed }) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `tooltip_disclosure_toggle${revealed ? " is-revealed" : ""}`;
  button.dataset.itemDisclosureToggle = "1";
  button.dataset.disclosureUrl = url;
  button.dataset.disclosureField = fieldKey;
  button.dataset.disclosureRevealed = revealed ? "1" : "0";
  button.setAttribute("aria-pressed", revealed ? "true" : "false");
  const label = revealed ? "Feld vor Spielern verbergen" : "Feld fuer Spieler freigeben";
  button.setAttribute("aria-label", label);
  button.setAttribute("title", label);
  return button;
}

function setDisclosureLockState(button, revealed) {
  if (!(button instanceof HTMLButtonElement)) {
    return;
  }
  button.dataset.disclosureRevealed = revealed ? "1" : "0";
  button.classList.toggle("is-revealed", revealed);
  button.setAttribute("aria-pressed", revealed ? "true" : "false");
  const label = revealed ? "Feld vor Spielern verbergen" : "Feld fuer Spieler freigeben";
  button.setAttribute("aria-label", label);
  button.setAttribute("title", label);
}

function syncDisclosureLocksFromHiddenFields(card, hiddenFields) {
  if (!(card instanceof HTMLElement) || !Array.isArray(hiddenFields)) {
    return;
  }
  const hidden = new Set(hiddenFields.map((field) => String(field || "").trim()).filter(Boolean));
  card.querySelectorAll("[data-item-disclosure-toggle]").forEach((button) => {
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    const fieldKey = String(button.dataset.disclosureField || "");
    if (!fieldKey) {
      return;
    }
    setDisclosureLockState(button, !hidden.has(fieldKey));
  });
}

function appendTooltipDisclosureLock(card, target, fieldKey, host) {
  const url = itemDisclosureUrlFromTarget(target);
  if (!url || !(host instanceof HTMLElement)) {
    return;
  }
  host.classList.add("has-tooltip-disclosure-lock");
  host.append(
    createDisclosureLockButton({
      url,
      fieldKey,
      revealed: fieldIsRevealedForTooltip(target, fieldKey),
    }),
  );
}

function addDisclosureLocksToTooltipCard(card, target) {
  if (!(card instanceof HTMLElement) || !(target instanceof HTMLElement)) {
    return;
  }
  if (!itemDisclosureUrlFromTarget(target)) {
    return;
  }
  const title = card.querySelector(".floating-tooltip-card__title");
  appendTooltipDisclosureLock(card, target, "name", title);

  const media = card.querySelector(".floating-tooltip-card__media");
  appendTooltipDisclosureLock(card, target, "image", media);

  const subtitle = card.querySelector(".floating-tooltip-card__subtitle");
  if (subtitle instanceof HTMLElement) {
    const text = String(subtitle.textContent || "").trim();
    const parts = text.split(/\s+-\s+/);
    subtitle.innerHTML = "";
    if (parts[0]) {
      const typeSpan = document.createElement("span");
      typeSpan.textContent = parts[0];
      subtitle.append(typeSpan);
      appendTooltipDisclosureLock(card, target, "item_type", typeSpan);
    }
    if (parts[1]) {
      subtitle.append(document.createTextNode(" - "));
      const qualitySpan = document.createElement("span");
      qualitySpan.textContent = parts.slice(1).join(" - ");
      subtitle.append(qualitySpan);
      appendTooltipDisclosureLock(card, target, "quality", qualitySpan);
    }
  }

  const detailFieldByLabel = new Map([
    ["Kaufpreis", "price"],
    ["Gewicht", "weight"],
    ["GK", "size_class"],
  ]);
  card.querySelectorAll(".floating-tooltip-card__details tbody tr").forEach((row) => {
    if (!(row instanceof HTMLTableRowElement)) {
      return;
    }
    const label = normalizeInlineText(row.cells[0]?.textContent || "");
    const fieldKey = detailFieldByLabel.get(label);
    if (fieldKey && row.cells[1] instanceof HTMLElement) {
      appendTooltipDisclosureLock(card, target, fieldKey, row.cells[1]);
    }
  });

  const lore = card.querySelector(".floating-tooltip-card__lore");
  const description = lore instanceof HTMLElement
    ? Array.from(lore.children).find((node) => node instanceof HTMLParagraphElement)
    : null;
  if (description instanceof HTMLElement) {
    appendTooltipDisclosureLock(card, target, "description", description);
  }
}

function applyDisclosureDisplayPayload(card, target, display) {
  if (!(card instanceof HTMLElement) || !display || typeof display !== "object") {
    return;
  }
  const hiddenFields = new Set(
    Array.isArray(display.hiddenFields)
      ? display.hiddenFields.map((field) => String(field || "").trim()).filter(Boolean)
      : [],
  );
  const textValue = (key) => String(display[key] ?? "");
  const visibleTextValue = (key) => {
    const value = textValue(key);
    return value || (hiddenFields.has(key) ? "Verborgen" : "");
  };
  card.querySelectorAll(".floating-tooltip-card__section--substance, .floating-tooltip-card__source").forEach((section) => {
    section.hidden = ["substance_stats", "description", "item_type"].some((key) => hiddenFields.has(key));
  });
  const title = card.querySelector(".floating-tooltip-card__title");
  if (title instanceof HTMLElement) {
    const lock = title.querySelector(".tooltip_disclosure_toggle");
    title.textContent = visibleTextValue("name") || "Details";
    if (lock) {
      title.append(lock);
    }
  }
  if (target instanceof HTMLElement && visibleTextValue("name")) {
    target.setAttribute("data-tooltip-title", visibleTextValue("name"));
  }

  const subtitle = card.querySelector(".floating-tooltip-card__subtitle");
  if (subtitle instanceof HTMLElement) {
    const itemTypeLock = subtitle.querySelector("[data-disclosure-field='item_type']");
    const qualityLock = subtitle.querySelector("[data-disclosure-field='quality']");
    const itemTypeText = visibleTextValue("item_type");
    const qualityText = visibleTextValue("quality");
    subtitle.innerHTML = "";
    if (itemTypeText || itemTypeLock) {
      const typeSpan = document.createElement("span");
      typeSpan.textContent = itemTypeText;
      if (itemTypeLock) {
        typeSpan.append(itemTypeLock);
      }
      subtitle.append(typeSpan);
    }
    if (qualityText || qualityLock) {
      if (subtitle.childNodes.length) {
        subtitle.append(document.createTextNode(" - "));
      }
      const qualitySpan = document.createElement("span");
      qualitySpan.textContent = qualityText;
      if (qualityLock) {
        qualitySpan.append(qualityLock);
      }
      subtitle.append(qualitySpan);
    }
    if (target instanceof HTMLElement) {
      target.setAttribute("data-tooltip-subtitle", subtitle.textContent || "");
    }
  }

  const detailFieldByLabel = new Map([
    ["Kaufpreis", "price"],
    ["Gewicht", "weight"],
    ["GK", "size_class"],
  ]);
  card.querySelectorAll(".floating-tooltip-card__details tbody tr").forEach((row) => {
    if (!(row instanceof HTMLTableRowElement) || !(row.cells[1] instanceof HTMLElement)) {
      return;
    }
    const fieldKey = detailFieldByLabel.get(normalizeInlineText(row.cells[0]?.textContent || ""));
    if (!fieldKey || !(fieldKey in display)) {
      return;
    }
    const lock = row.cells[1].querySelector(".tooltip_disclosure_toggle");
    row.cells[1].textContent = visibleTextValue(fieldKey);
    if (lock) {
      row.cells[1].append(lock);
    }
  });

  const description = card.querySelector(".floating-tooltip-card__lore > p, .floating-tooltip-card__lore > div:last-child");
  if (description instanceof HTMLElement && "description" in display) {
    const lock = description.querySelector(".tooltip_disclosure_toggle");
    description.innerHTML = renderTooltipMarkup(visibleTextValue("description"));
    if (lock) {
      description.append(lock);
    }
  }

  const media = card.querySelector(".floating-tooltip-card__media");
  let image = card.querySelector(".floating-tooltip-card__image");
  if (!(image instanceof HTMLImageElement) && media instanceof HTMLElement && textValue("image")) {
    image = document.createElement("img");
    image.className = "floating-tooltip-card__image";
    image.alt = "";
    media.prepend(image);
  }
  if (image instanceof HTMLImageElement && "image" in display) {
    image.src = textValue("image");
    image.hidden = !textValue("image");
    if (target instanceof HTMLElement) {
      target.setAttribute("data-tooltip-image", textValue("image"));
    }
  }
  if (target instanceof HTMLElement && Array.isArray(display.hiddenFields)) {
    target.setAttribute("data-tooltip-hidden-fields", display.hiddenFields.join(","));
  }
}

function syncTooltipCardMediaHeight(card) {
  if (!(card instanceof HTMLElement)) {
    return;
  }
  const content = card.querySelector(".floating-tooltip-card__content.has-media");
  const media = card.querySelector(".floating-tooltip-card__media");
  const details = card.querySelector(".floating-tooltip-card__details");
  if (!(content instanceof HTMLElement) || !(media instanceof HTMLElement) || !(details instanceof HTMLElement)) {
    return;
  }
  const frame = card.querySelector(".floating-tooltip-card__frame");
  const detailsHeight = details.offsetHeight;
  const frameHeight = frame instanceof HTMLElement ? frame.offsetHeight : 0;
  const preferredHeight = frameHeight > 0
    ? Math.round(frameHeight * 0.4)
    : Math.round(detailsHeight * 0.9);
  if (preferredHeight > 0 || detailsHeight > 0) {
    const clampedHeight = Math.min(Math.max(preferredHeight || detailsHeight, 180), 320);
    const computedWidth = Math.round(clampedHeight / Math.SQRT2);
    card.style.setProperty("--tooltip-card-media-height", `${clampedHeight}px`);
    card.style.setProperty("--tooltip-card-media-width", `${computedWidth}px`);
    media.style.width = `${computedWidth}px`;
    media.style.height = `${clampedHeight}px`;
    return;
  }
  card.style.removeProperty("--tooltip-card-media-height");
  card.style.removeProperty("--tooltip-card-media-width");
  media.style.width = "";
  media.style.height = "";
}

export function syncTooltipCardLayout(card, { maxHeight } = {}) {
  if (!(card instanceof HTMLElement)) {
    return;
  }
  const frame = card.querySelector(".floating-tooltip-card__frame");
  const lore = card.querySelector(".floating-tooltip-card__lore");
  if (!(frame instanceof HTMLElement) || !(lore instanceof HTMLElement)) {
    return;
  }

  frame.style.height = "";
  frame.style.maxHeight = "";
  lore.style.height = "";
  lore.style.maxHeight = "";

  const maxFrameHeight = maxHeight ?? Math.min(760 * 1.4142, window.innerHeight - 24);
  const naturalFrameHeight = frame.scrollHeight;
  if (naturalFrameHeight <= maxFrameHeight + 1) {
    return;
  }

  const frameStyle = window.getComputedStyle(frame);
  const framePaddingY = (
    Number.parseFloat(frameStyle.paddingTop || "0")
    + Number.parseFloat(frameStyle.paddingBottom || "0")
  );
  const visibleChildren = Array.from(frame.children).filter((child) => (
    child instanceof HTMLElement
    && child !== lore
    && window.getComputedStyle(child).display !== "none"
  ));
  const siblingHeight = visibleChildren.reduce((total, child) => total + child.offsetHeight, 0);
  const gap = Number.parseFloat(frameStyle.rowGap || frameStyle.gap || "0") || 0;
  const totalGapHeight = gap * visibleChildren.length;
  const availableLoreHeight = Math.max(
    120,
    Math.floor(maxFrameHeight - framePaddingY - siblingHeight - totalGapHeight),
  );

  frame.style.height = `${Math.floor(maxFrameHeight)}px`;
  frame.style.maxHeight = `${Math.floor(maxFrameHeight)}px`;
  lore.style.height = `${availableLoreHeight}px`;
  lore.style.maxHeight = `${availableLoreHeight}px`;
}

function bindFloatingCardInteractions(card, { onClose } = {}) {
  if (!(card instanceof HTMLElement) || card.dataset.tooltipCardBound === "1") {
    return;
  }
  card.dataset.tooltipCardBound = "1";

  let dragPointerId = null;
  let dragOffsetX = 0;
  let dragOffsetY = 0;

  const clampPosition = (left, top) => {
    const viewportPadding = 12;
    const cardRect = card.getBoundingClientRect();
    const maxLeft = Math.max(viewportPadding, window.innerWidth - cardRect.width - viewportPadding);
    const maxTop = Math.max(viewportPadding, window.innerHeight - cardRect.height - viewportPadding);
    return {
      left: Math.min(Math.max(viewportPadding, left), maxLeft),
      top: Math.min(Math.max(viewportPadding, top), maxTop),
    };
  };

  card.addEventListener("click", (event) => {
    const closeButton = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-close]")
      : null;
    if (closeButton) {
      onClose?.();
      return;
    }
    event.stopPropagation();
  });

  card.addEventListener("pointerdown", (event) => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    const closeButton = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-close]")
      : null;
    if (closeButton) {
      return;
    }
    const nestedInteractive = event.target instanceof Element
      ? event.target.closest("button, a, input, select, textarea, label, form, details")
      : null;
    if (nestedInteractive) {
      return;
    }
    const handle = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-drag-handle]")
      : null;
    if (!(handle instanceof HTMLElement)) {
      return;
    }
    const rect = card.getBoundingClientRect();
    dragPointerId = event.pointerId;
    dragOffsetX = event.clientX - rect.left;
    dragOffsetY = event.clientY - rect.top;
    card.classList.add("is-dragging");
    handle.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  });

  card.addEventListener("pointermove", (event) => {
    if (dragPointerId !== event.pointerId) {
      return;
    }
    const clamped = clampPosition(event.clientX - dragOffsetX, event.clientY - dragOffsetY);
    card.style.left = `${clamped.left}px`;
    card.style.top = `${clamped.top}px`;
  });

  const finishDrag = (event) => {
    if (dragPointerId !== event.pointerId) {
      return;
    }
    dragPointerId = null;
    card.classList.remove("is-dragging");
  };

  card.addEventListener("pointerup", finishDrag);
  card.addEventListener("pointercancel", finishDrag);

  card._tooltipClampPosition = clampPosition;
}

export function initTooltips() {
  const suppressMobileRollTooltip = (target) => window.matchMedia("(max-width: 900px)").matches
    && Boolean(target?.closest("[data-quickslot-roll]"));
  const initShopInfoButtons = () => {
    document.querySelectorAll("#shopWindow [data-shop-item], #learnWindow [data-learn-source]").forEach((row) => {
      const target = row.matches(".tooltip_target[data-tooltip]")
        ? row : row.querySelector(".tooltip_target[data-tooltip]");
      const cell = row.querySelector("td");
      if (!target || !cell || cell.querySelector("[data-shop-tooltip-info]")) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "shop_tooltip_info";
      button.dataset.shopTooltipInfo = "1";
      button.textContent = "i";
      button.setAttribute("aria-label", `Details zu ${target.getAttribute("data-tooltip-title") || row.dataset.name || row.dataset.shopName || "Eintrag"}`);
      cell.classList.add("shop_item_name--with-info");
      cell.prepend(button);
    });
  };
  initShopInfoButtons();
  document.addEventListener("charsheet:partials-applied", initShopInfoButtons);
  document.addEventListener("charsheet:window-loaded", initShopInfoButtons);
  const dbAnchors = document.querySelectorAll(".db_tooltip_anchor[data-db-tooltip]");
  dbAnchors.forEach((anchor) => {
    const text = anchor.getAttribute("data-db-tooltip") || "";
    if (!text.trim()) {
      return;
    }
    anchor.classList.add("tooltip_target");
    if (!anchor.getAttribute("data-tooltip")) {
      anchor.setAttribute("data-tooltip", text);
    }
    if (!anchor.getAttribute("data-tooltip-side")) {
      anchor.setAttribute("data-tooltip-side", "right");
    }
    anchor.removeAttribute("data-db-tooltip");
  });

  if (document.body.dataset.tooltipBound === "1") {
    return;
  }
  document.body.dataset.tooltipBound = "1";

  const tooltip = document.createElement("div");
  tooltip.className = "floating-tooltip";
  document.body.appendChild(tooltip);

  const card = document.createElement("div");
  card.className = "floating-tooltip-card";
  document.body.appendChild(card);

  const SHOW_DELAY_MS = 1100;
  const HIDE_HOLD_MS = 380;
  const CARD_STORAGE_KEY = "charsheet.tooltipCard";
  const skillCards = new Map();
  let activeTarget = null;
  let activeCardTarget = null;
  let pendingTarget = null;
  let showTimeoutId = null;
  let hideTimeoutId = null;
  let lastMouseX = 0;
  let lastMouseY = 0;
  let dragPointerId = null;
  let dragOffsetX = 0;
  let dragOffsetY = 0;

  document.addEventListener("click", async (event) => {
    const disclosureButton = event.target instanceof Element ? event.target.closest("[data-item-disclosure-toggle]") : null;
    if (disclosureButton instanceof HTMLButtonElement) {
      event.preventDefault();
      event.stopPropagation();
      if (disclosureButton.disabled) {
        return;
      }
      const url = String(disclosureButton.dataset.disclosureUrl || "");
      const fieldKey = String(disclosureButton.dataset.disclosureField || "");
      if (!url || !fieldKey) {
        return;
      }
      disclosureButton.disabled = true;
      const currentlyRevealed = disclosureButton.dataset.disclosureRevealed !== "0";
      const revealed = !currentlyRevealed;
      try {
        const data = new FormData();
        data.set("_response_format", "json");
        data.set("field_key", fieldKey);
        data.set("revealed", revealed ? "1" : "0");
        const response = await fetch(url, {
          method: "POST",
          headers: {
            "X-CSRFToken": getCsrfToken(),
            "X-Requested-With": "XMLHttpRequest",
            Accept: "application/json",
          },
          credentials: "same-origin",
          body: data,
        });
        if (!response.ok) {
          throw new Error("item disclosure failed");
        }
        const payload = await response.json();
        if (!payload?.ok) {
          throw new Error("item disclosure invalid");
        }
        applyDisclosureDisplayPayload(card, activeCardTarget, payload.display);
        if (Array.isArray(payload.display?.hiddenFields)) {
          syncDisclosureLocksFromHiddenFields(card, payload.display.hiddenFields);
        } else {
          setDisclosureLockState(disclosureButton, revealed);
        }
        if (activeCardTarget instanceof HTMLElement) {
          const hiddenFields = new Set(String(activeCardTarget.getAttribute("data-tooltip-hidden-fields") || "")
            .split(",")
            .map((value) => value.trim())
            .filter(Boolean));
          if (revealed) {
            hiddenFields.delete(fieldKey);
          } else {
            hiddenFields.add(fieldKey);
          }
          activeCardTarget.setAttribute("data-tooltip-hidden-fields", Array.from(hiddenFields).sort().join(","));
        }
        applySheetPartials(payload);
      } catch (_error) {
        window.alert("Sichtbarkeit konnte nicht gespeichert werden.");
      } finally {
        disclosureButton.disabled = false;
      }
      return;
    }

    const visibilityButton = event.target instanceof Element ? event.target.closest("[data-item-reveal-all], [data-item-hide-all]") : null;
    if (visibilityButton instanceof HTMLButtonElement) {
      event.preventDefault();
      event.stopPropagation();
      if (visibilityButton.disabled) {
        return;
      }
      visibilityButton.disabled = true;
      try {
        const response = await fetch(String(visibilityButton.dataset.itemVisibilityUrl || ""), {
          method: "POST",
          headers: {
            "X-CSRFToken": getCsrfToken(),
            "X-Requested-With": "XMLHttpRequest",
            Accept: "application/json",
          },
          credentials: "same-origin",
        });
        if (!response.ok) {
          throw new Error("item visibility failed");
        }
        const payload = await response.json();
        if (!payload?.ok) {
          throw new Error("item visibility invalid");
        }
        const revealed = visibilityButton.hasAttribute("data-item-reveal-all");
        card.querySelectorAll("[data-item-effect-identification]").forEach((button) => {
          if (!(button instanceof HTMLButtonElement)) {
            return;
          }
          button.dataset.effectIdentified = revealed ? "1" : "0";
          button.classList.toggle("is-identified", revealed);
          button.setAttribute("aria-pressed", revealed ? "true" : "false");
          const label = revealed ? "Effekt vor Spielern verbergen" : "Effekt für Spieler freigeben";
          button.setAttribute("aria-label", label);
          button.setAttribute("title", label);
        });
      } catch (_error) {
        window.alert("Sichtbarkeit konnte nicht gespeichert werden.");
      } finally {
        visibilityButton.disabled = false;
      }
      return;
    }

    const identifyButton = event.target instanceof Element ? event.target.closest("[data-item-effect-identification]") : null;
    if (identifyButton instanceof HTMLButtonElement) {
      event.preventDefault();
      event.stopPropagation();
      if (identifyButton.disabled) {
        return;
      }
      identifyButton.disabled = true;
      const targetKey = activeCardTarget instanceof HTMLElement
        ? String(activeCardTarget.getAttribute("data-tooltip-card-key") || "").trim()
        : "";
      const targetSignature = activeCardTarget instanceof HTMLElement
        ? buildCardTargetSignature(activeCardTarget)
        : "";
      const previousLeft = card.style.left;
      const previousTop = card.style.top;
      const source = String(identifyButton.dataset.effectSource || "");
      const ids = String(identifyButton.dataset.effectIds || "")
        .split(",")
        .map((value) => value.trim())
        .filter(Boolean);
      const nextIdentified = identifyButton.dataset.effectIdentified !== "1";
      const formData = new FormData();
      ids.forEach((id) => {
        formData.append("effect", `${source}:${id}:${nextIdentified ? "1" : "0"}`);
      });
      try {
        const response = await fetch(String(identifyButton.dataset.effectIdentificationUrl || ""), {
          method: "POST",
          body: formData,
          headers: {
            "X-CSRFToken": getCsrfToken(),
            "X-Requested-With": "XMLHttpRequest",
            Accept: "application/json",
          },
          credentials: "same-origin",
        });
        if (!response.ok) {
          throw new Error("effect identification failed");
        }
        const payload = await response.json();
        if (!payload?.ok) {
          throw new Error("effect identification invalid");
        }
        applySheetPartials(payload);
        const nextTarget = Array.from(document.querySelectorAll(".tooltip_target[data-tooltip][data-tooltip-mode='card']")).find((target) => {
          if (!(target instanceof HTMLElement)) {
            return false;
          }
          if (targetKey && String(target.getAttribute("data-tooltip-card-key") || "").trim() === targetKey) {
            return true;
          }
          return !targetKey && targetSignature && buildCardTargetSignature(target) === targetSignature;
        });
        if (nextTarget instanceof HTMLElement) {
          activeCardTarget = nextTarget;
          saveCardState(nextTarget);
          openCard(nextTarget, {
            preservePosition: true,
            previousLeft,
            previousTop,
          });
        }
        identifyButton.dataset.effectIdentified = nextIdentified ? "1" : "0";
        identifyButton.classList.toggle("is-identified", nextIdentified);
        identifyButton.setAttribute("aria-pressed", nextIdentified ? "true" : "false");
        const label = nextIdentified ? "Effekt vor Spielern verbergen" : "Effekt für Spieler freigeben";
        identifyButton.setAttribute("aria-label", label);
        identifyButton.setAttribute("title", label);
      } catch (_error) {
        window.alert("Effektfreigabe fehlgeschlagen.");
      } finally {
        identifyButton.disabled = false;
      }
      return;
    }

    const counterButton = event.target instanceof Element ? event.target.closest("[data-counter-delta]") : null;
    if (counterButton instanceof HTMLButtonElement) {
      event.preventDefault();
      event.stopImmediatePropagation();
      const counter = counterButton.closest("[data-item-effect-counter]");
      if (!counter || counterButton.disabled || counter.dataset.counterReadOnly === "1" || counter.dataset.busy === "1") return;
      counter.dataset.busy = "1";
      counter.querySelectorAll("button").forEach((button) => { button.disabled = true; });
      const formData = new FormData();
      formData.set("source_type", counter.dataset.effectSource || "");
      formData.set("effect_ids", counter.dataset.effectIds || "");
      formData.set("delta", counterButton.dataset.counterDelta || "");
      try {
        const response = await fetch(counter.dataset.counterUrl, {
          method: "POST",
          body: formData,
          headers: {
            "X-CSRFToken": getCsrfToken(),
            "X-Requested-With": "XMLHttpRequest",
            Accept: "application/json",
          },
          credentials: "same-origin",
        });
        if (!response.ok) throw new Error("counter update failed");
        const payload = await response.json();
        if (!payload?.ok) throw new Error("counter update invalid");
        updateItemEffectCounter(counter, payload.value);
        if (activeCardTarget) saveCardState(activeCardTarget);
      } catch (_error) {
        window.alert("Zähler konnte nicht gespeichert werden.");
      } finally {
        counter.dataset.busy = "0";
        const value = Number(counter.querySelector("output").textContent);
        counter.querySelectorAll("button").forEach((button) => {
          const bound = button.dataset.counterDelta === "-1" ? counter.dataset.counterMin : counter.dataset.counterMax;
          button.disabled = counter.dataset.counterReadOnly === "1" || bound !== "" && (button.dataset.counterDelta === "-1" ? value <= Number(bound) : value >= Number(bound));
        });
      }
      return;
    }

    const button = event.target instanceof Element ? event.target.closest("[data-item-effect-toggle]") : null;
    if (!(button instanceof HTMLButtonElement)) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    if (button.disabled) {
      return;
    }
    button.disabled = true;
    const targetKey = activeCardTarget instanceof HTMLElement
      ? String(activeCardTarget.getAttribute("data-tooltip-card-key") || "").trim()
      : "";
    const targetSignature = activeCardTarget instanceof HTMLElement
      ? buildCardTargetSignature(activeCardTarget)
      : "";
    const currentDisplayActive = button.dataset.effectActive === "1";
    const nextUnderlyingActive = button.dataset.effectToggleInverted === "1"
      ? currentDisplayActive
      : !currentDisplayActive;
    const nextDisplayActive = !currentDisplayActive;
    const formData = new FormData();
    formData.set("source_type", String(button.dataset.effectSource || ""));
    formData.set("effect_ids", String(button.dataset.effectIds || ""));
    formData.set("active", nextUnderlyingActive ? "1" : "0");
    try {
      const response = await fetch(String(button.dataset.effectToggleUrl || ""), {
        method: "POST",
        body: formData,
        headers: {
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "XMLHttpRequest",
          Accept: "application/json",
        },
        credentials: "same-origin",
      });
      if (!response.ok) {
        throw new Error("effect toggle failed");
      }
      const payload = await response.json();
      if (!payload?.ok) {
        throw new Error("effect toggle invalid");
      }
      applySheetPartials(payload);
      tooltip.classList.remove("is-visible");
      activeTarget = null;
      button.dataset.effectActive = nextDisplayActive ? "1" : "0";
      button.classList.toggle("is-active", nextDisplayActive);
      button.setAttribute("aria-pressed", nextDisplayActive ? "true" : "false");
      const label = nextDisplayActive ? "Effekt deaktivieren" : "Effekt aktivieren";
      button.setAttribute("aria-label", label);
      button.setAttribute("title", label);
      button.disabled = false;
      const nextTarget = Array.from(document.querySelectorAll(".tooltip_target[data-tooltip][data-tooltip-mode='card']")).find((target) => {
        if (!(target instanceof HTMLElement)) {
          return false;
        }
        if (targetKey && String(target.getAttribute("data-tooltip-card-key") || "").trim() === targetKey) {
          return true;
        }
        return !targetKey && targetSignature && buildCardTargetSignature(target) === targetSignature;
      });
      if (nextTarget instanceof HTMLElement) {
        activeCardTarget = nextTarget;
        saveCardState(nextTarget);
      }
    } catch (_error) {
      button.disabled = false;
    }
  }, { capture: true });

  document.addEventListener("mousemove", (event) => {
    lastMouseX = event.clientX;
    lastMouseY = event.clientY;
    if (
      activeTarget
      && (activeTarget.getAttribute("data-tooltip-side") || "left") === "cursor-right"
      && tooltip.classList.contains("is-visible")
    ) {
      positionTooltip(activeTarget);
    }
  }, { passive: true });

  const clearShowTimer = () => {
    if (showTimeoutId) {
      window.clearTimeout(showTimeoutId);
      showTimeoutId = null;
    }
  };

  const readCardState = () => loadJsonStorage(CARD_STORAGE_KEY, null);

  const buildCardTargetSignature = (target) => {
    if (!(target instanceof HTMLElement)) {
      return "";
    }
    const explicitId = String(
      target.getAttribute("data-tooltip-persist-id")
      || target.getAttribute("data-tooltip-card-key")
      || "",
    ).trim();
    if (explicitId) {
      return explicitId;
    }
    const title = normalizeInlineText(target.getAttribute("data-tooltip-title") || target.textContent || "");
    const subtitle = normalizeInlineText(target.getAttribute("data-tooltip-subtitle") || "");
    const image = String(target.getAttribute("data-tooltip-image") || "").trim();
    const text = String(target.getAttribute("data-tooltip") || "")
      .replace(/\r\n/g, "\n")
      .replace(/\\n/g, "\n")
      .trim();
    return [title, subtitle, image, text].join("||");
  };

  const saveCardState = (target) => {
    if (!(target instanceof HTMLElement)) {
      saveJsonStorage(CARD_STORAGE_KEY, null);
      return;
    }
    saveJsonStorage(CARD_STORAGE_KEY, {
      signature: buildCardTargetSignature(target),
    });
  };

  const findPersistedCardTarget = () => {
    const persisted = readCardState();
    const signature = String(persisted?.signature || "").trim();
    if (!signature) {
      return null;
    }
    return Array.from(document.querySelectorAll(".tooltip_target[data-tooltip][data-tooltip-mode='card']")).find((target) => (
      target instanceof HTMLElement && buildCardTargetSignature(target) === signature
    )) || null;
  };

  const closeCard = () => {
    card.classList.remove("is-visible", "is-dragging");
    card.innerHTML = "";
    activeCardTarget = null;
    dragPointerId = null;
    saveCardState(null);
  };

  const scheduleHide = () => {
    if (hideTimeoutId) {
      window.clearTimeout(hideTimeoutId);
    }
    hideTimeoutId = window.setTimeout(() => {
      tooltip.classList.remove("is-visible");
      activeTarget = null;
      pendingTarget = null;
      hideTimeoutId = null;
    }, HIDE_HOLD_MS);
  };

  const showInlineTooltip = (target) => {
    if (suppressMobileRollTooltip(target)) return;
    const text = String(target.getAttribute("data-tooltip") || "")
      .replace(/\r\n/g, "\n")
      .replace(/\\n/g, "\n");
    if (!text.trim()) {
      return;
    }
    const variant = String(target.getAttribute("data-tooltip-variant") || "").trim();
    tooltip.className = variant
      ? `floating-tooltip floating-tooltip--${variant}`
      : "floating-tooltip";
    tooltip.innerHTML = renderTooltipMarkup(text) + cardSources(target);
    if (target.matches(".trait_line[data-tooltip-title]")) {
      const heading = document.createElement("p");
      const title = escapeHtml(target.getAttribute("data-tooltip-title") || "");
      const subtitle = escapeHtml(target.getAttribute("data-tooltip-subtitle") || "");
      heading.innerHTML = `<strong>${title}</strong>${subtitle ? `<br>${subtitle}` : ""}`;
      tooltip.prepend(heading);
    }
    tooltip.classList.toggle("has-markdown-table", Boolean(tooltip.querySelector(".tooltip_markdown_table")));
    activeTarget = target;
    tooltip.classList.add("is-visible");
    positionTooltip(target);
  };

  const positionTooltip = (target) => {
    const gap = 10;
    const viewportPadding = 8;
    const tooltipRect = tooltip.getBoundingClientRect();
    const preferredSide = target.getAttribute("data-tooltip-side") || "left";

    let left;
    let top;

    if (preferredSide === "left") {
      left = lastMouseX - tooltipRect.width - gap - 4;
    } else {
      left = lastMouseX + gap + 4;
    }
    if (left + tooltipRect.width > window.innerWidth - viewportPadding) {
      left = lastMouseX - tooltipRect.width - gap - 4;
    }
    if (left < viewportPadding) {
      left = lastMouseX + gap + 4;
    }
    tooltip.dataset.placement = left < lastMouseX ? "left" : "right";

    top = lastMouseY - tooltipRect.height / 2;

    const maxTop = window.innerHeight - tooltipRect.height - viewportPadding;
    if (top > maxTop) top = maxTop;

    const maxLeft = window.innerWidth - tooltipRect.width - viewportPadding;
    tooltip.style.left = `${Math.max(viewportPadding, Math.min(left, maxLeft))}px`;
    tooltip.style.top = `${Math.max(viewportPadding, top)}px`;
  };

  const clampCardPosition = (left, top) => {
    const viewportPadding = 12;
    const cardRect = card.getBoundingClientRect();
    const maxLeft = Math.max(viewportPadding, window.innerWidth - cardRect.width - viewportPadding);
    const maxTop = Math.max(viewportPadding, window.innerHeight - cardRect.height - viewportPadding);
    return {
      left: Math.min(Math.max(viewportPadding, left), maxLeft),
      top: Math.min(Math.max(viewportPadding, top), maxTop),
    };
  };

  const positionCardFromTarget = (target) => {
    const viewportPadding = 12;
    const gap = 18;
    const rect = target.getBoundingClientRect();
    const cardRect = card.getBoundingClientRect();
    let left = rect.right + gap;
    if (left + cardRect.width > window.innerWidth - viewportPadding) {
      left = rect.left - cardRect.width - gap;
    }
    if (left < viewportPadding) {
      left = Math.max(viewportPadding, (window.innerWidth - cardRect.width) / 2);
    }
    let top = rect.top;
    if (top + cardRect.height > window.innerHeight - viewportPadding) {
      top = window.innerHeight - cardRect.height - viewportPadding;
    }
    const clamped = clampCardPosition(left, top);
    card.style.left = `${clamped.left}px`;
    card.style.top = `${clamped.top}px`;
  };

  const syncCardVariant = (cardEl, target) => {
    const variant = String(target.getAttribute("data-tooltip-card-variant") || "").trim();
    cardEl.className = variant
      ? `floating-tooltip-card floating-tooltip-card--${variant}`
      : "floating-tooltip-card";
    cardEl.classList.toggle("floating-tooltip-card--item", String(target.getAttribute("data-tooltip-card-key") || "").startsWith("item:"));
  };

  const openCard = (target, { preservePosition = false, previousLeft = "", previousTop = "" } = {}) => {
    if (suppressMobileRollTooltip(target)) return;
    const text = String(target.getAttribute("data-tooltip") || "")
      .replace(/\r\n/g, "\n")
      .replace(/\\n/g, "\n");
    if (!text.trim()) {
      return;
    }
    syncCardVariant(card, target);
    card.innerHTML = buildTooltipCardMarkup({
      itemTarget: target,
      title: normalizeInlineText(target.getAttribute("data-tooltip-title") || target.textContent || "Details"),
      subtitle: normalizeInlineText(target.getAttribute("data-tooltip-subtitle") || ""),
      image: String(target.getAttribute("data-tooltip-image") || "").trim(),
      accent: String(target.getAttribute("data-tooltip-accent") || "").trim(),
      bodyMarkup: renderTooltipMarkup(text),
      effectMarkup: renderTooltipMarkup(target.getAttribute("data-tooltip-effect") || ""),
      weaknessMarkup: renderTooltipMarkup(target.getAttribute("data-tooltip-weakness") || ""),
      includeExtraSections: String(target.getAttribute("data-tooltip-card-extra-sections") || "").trim() !== "none",
      disclosureControls: Boolean(itemDisclosureUrlFromTarget(target)),
      headerImage: target.getAttribute("data-tooltip-image-layout") === "header",
      radarMarkup: buildSpellAttributeRadarMarkup(target),
    });
    addDisclosureLocksToTooltipCard(card, target);
    card.classList.add("is-visible");
    activeCardTarget = target;
    saveCardState(target);
    syncTooltipCardMediaHeight(card);
    syncTooltipCardLayout(card);
    const cardImage = card.querySelector(".floating-tooltip-card__image");
    if (cardImage instanceof HTMLImageElement) {
      if (cardImage.complete) {
        syncTooltipCardMediaHeight(card);
        syncTooltipCardLayout(card);
      } else {
        cardImage.addEventListener("load", () => {
          syncTooltipCardMediaHeight(card);
          syncTooltipCardLayout(card);
        }, { once: true });
      }
    }
    if (preservePosition && previousLeft && previousTop) {
      const clamped = clampCardPosition(
        Number.parseFloat(previousLeft),
        Number.parseFloat(previousTop),
      );
      card.style.left = `${clamped.left}px`;
      card.style.top = `${clamped.top}px`;
      return;
    }
    positionCardFromTarget(target);
  };

  const closeSkillCard = (key) => {
    const entry = skillCards.get(key);
    if (!entry) {
      return;
    }
    entry.card.remove();
    skillCards.delete(key);
  };

  const positionSkillCardFromTarget = (target, cardEl, stackIndex = 0) => {
    const viewportPadding = 12;
    const gap = 14;
    const rect = target.getBoundingClientRect();
    const cardRect = cardEl.getBoundingClientRect();
    let left = rect.right + gap + Math.min(stackIndex, 5) * 18;
    if (left + cardRect.width > window.innerWidth - viewportPadding) {
      left = rect.left - cardRect.width - gap - Math.min(stackIndex, 5) * 18;
    }
    if (left < viewportPadding) {
      left = Math.max(viewportPadding, (window.innerWidth - cardRect.width) / 2);
    }
    let top = rect.top + Math.min(stackIndex, 5) * 18;
    if (top + cardRect.height > window.innerHeight - viewportPadding) {
      top = window.innerHeight - cardRect.height - viewportPadding;
    }
    const clampPosition = typeof cardEl._tooltipClampPosition === "function"
      ? cardEl._tooltipClampPosition
      : ((nextLeft, nextTop) => ({ left: nextLeft, top: nextTop }));
    const clamped = clampPosition(left, top);
    cardEl.style.left = `${clamped.left}px`;
    cardEl.style.top = `${clamped.top}px`;
  };

  const syncFloatingCard = (cardEl) => {
    syncTooltipCardMediaHeight(cardEl);
    syncTooltipCardLayout(cardEl);
    const cardImage = cardEl.querySelector(".floating-tooltip-card__image");
    if (cardImage instanceof HTMLImageElement && !cardImage.complete) {
      cardImage.addEventListener("load", () => {
        syncTooltipCardMediaHeight(cardEl);
        syncTooltipCardLayout(cardEl);
      }, { once: true });
    }
  };

  const openSkillCard = (target) => {
    if (suppressMobileRollTooltip(target)) return;
    const text = String(target.getAttribute("data-tooltip") || "")
      .replace(/\r\n/g, "\n")
      .replace(/\\n/g, "\n");
    if (!text.trim()) {
      return;
    }
    const key = String(
      target.getAttribute("data-tooltip-card-key")
      || target.getAttribute("data-tooltip-persist-id")
      || buildCardTargetSignature(target),
    ).trim();
    if (!key) {
      return;
    }
    if (skillCards.has(key)) {
      closeSkillCard(key);
      return;
    }

    const cardEl = document.createElement("div");
    const variant = String(target.getAttribute("data-tooltip-card-variant") || "").trim();
    cardEl.className = variant
      ? `floating-tooltip-card floating-tooltip-card--${variant}`
      : "floating-tooltip-card";
    cardEl.dataset.tooltipCardKey = key;
    cardEl.classList.toggle("floating-tooltip-card--item", key.startsWith("item:"));
    cardEl.innerHTML = buildTooltipCardMarkup({
      itemTarget: target,
      title: normalizeInlineText(target.getAttribute("data-tooltip-title") || target.textContent || "Details"),
      subtitle: normalizeInlineText(target.getAttribute("data-tooltip-subtitle") || ""),
      image: String(target.getAttribute("data-tooltip-image") || "").trim(),
      accent: String(target.getAttribute("data-tooltip-accent") || "").trim(),
      bodyMarkup: renderTooltipMarkup(text),
      effectMarkup: renderTooltipMarkup(target.getAttribute("data-tooltip-effect") || ""),
      weaknessMarkup: renderTooltipMarkup(target.getAttribute("data-tooltip-weakness") || ""),
      includeExtraSections: String(target.getAttribute("data-tooltip-card-extra-sections") || "").trim() !== "none",
      headerImage: target.getAttribute("data-tooltip-image-layout") === "header",
      radarMarkup: buildSpellAttributeRadarMarkup(target),
    });
    cardEl.classList.add("is-visible");
    document.body.appendChild(cardEl);
    bindFloatingCardInteractions(cardEl, { onClose: () => closeSkillCard(key) });
    syncFloatingCard(cardEl);
    positionSkillCardFromTarget(target, cardEl, skillCards.size);
    skillCards.set(key, { card: cardEl, target });
  };

  card.addEventListener("click", (event) => {
    const closeButton = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-close]")
      : null;
    if (closeButton) {
      closeCard();
      return;
    }
    event.stopPropagation();
  }, true);

  card.addEventListener("wheel", (event) => {
    if (!card.classList.contains("floating-tooltip-card--technique")) {
      return;
    }
    const lore = card.querySelector(".floating-tooltip-card__lore");
    if (!(lore instanceof HTMLElement)) {
      return;
    }
    const previousScrollTop = lore.scrollTop;
    lore.scrollTop += event.deltaY;
    if (lore.scrollTop !== previousScrollTop) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, { passive: false });

  card.addEventListener("pointerdown", (event) => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    const closeButton = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-close]")
      : null;
    if (closeButton) {
      return;
    }
    const nestedInteractive = event.target instanceof Element
      ? event.target.closest("button, a, input, select, textarea, label, form, details")
      : null;
    if (nestedInteractive) {
      return;
    }
    const handle = event.target instanceof Element
      ? event.target.closest("[data-tooltip-card-drag-handle]")
      : null;
    if (!(handle instanceof HTMLElement)) {
      return;
    }
    const rect = card.getBoundingClientRect();
    dragPointerId = event.pointerId;
    dragOffsetX = event.clientX - rect.left;
    dragOffsetY = event.clientY - rect.top;
    card.classList.add("is-dragging");
    handle.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  });

  card.addEventListener("pointermove", (event) => {
    if (dragPointerId !== event.pointerId) {
      return;
    }
    const clamped = clampCardPosition(event.clientX - dragOffsetX, event.clientY - dragOffsetY);
    card.style.left = `${clamped.left}px`;
    card.style.top = `${clamped.top}px`;
  });

  const finishDrag = (event) => {
    if (dragPointerId !== event.pointerId) {
      return;
    }
    dragPointerId = null;
    card.classList.remove("is-dragging");
  };

  card.addEventListener("pointerup", finishDrag);
  card.addEventListener("pointercancel", finishDrag);

  document.addEventListener("focusin", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLElement)
      || !target.matches(".inv_quality_strip[data-tooltip]")) return;
    clearShowTimer();
    if (hideTimeoutId) {
      window.clearTimeout(hideTimeoutId);
      hideTimeoutId = null;
    }
    showInlineTooltip(target);
  });

  document.addEventListener("focusout", (event) => {
    if (event.target instanceof HTMLElement
      && event.target.matches(".inv_quality_strip[data-tooltip]")) {
      scheduleHide();
    }
  });

  document.addEventListener("mouseover", (event) => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    const target = event.target instanceof Element ? event.target.closest(".tooltip_target[data-tooltip]") : null;
    if (
      !(target instanceof HTMLElement)
      || target.dataset.tooltipMode === "card"
      || target.dataset.tooltipInline === "off"
    ) {
      return;
    }
    if (activeTarget?.getAttribute("data-tooltip-trigger") === "click") {
      return;
    }
    if (target.getAttribute("data-tooltip-trigger") === "click") {
      return;
    }
    const text = String(target.getAttribute("data-tooltip") || "")
      .replace(/\r\n/g, "\n")
      .replace(/\\n/g, "\n");
    if (!text.trim()) {
      return;
    }
    if (activeTarget?.getAttribute("data-tooltip-trigger") === "click") {
      return;
    }

    if (hideTimeoutId) {
      window.clearTimeout(hideTimeoutId);
      hideTimeoutId = null;
    }
    clearShowTimer();
    if (activeTarget && activeTarget !== target) {
      tooltip.classList.remove("is-visible");
      activeTarget = null;
    }

    pendingTarget = target;
    showTimeoutId = window.setTimeout(() => {
      if (pendingTarget !== target) {
        return;
      }
      showInlineTooltip(target);
      showTimeoutId = null;
    }, SHOW_DELAY_MS);
  });

  document.addEventListener("mouseout", (event) => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    const target = event.target instanceof Element ? event.target.closest(".tooltip_target[data-tooltip]") : null;
    if (
      !(target instanceof HTMLElement)
      || target.dataset.tooltipMode === "card"
      || target.dataset.tooltipInline === "off"
    ) {
      return;
    }
    if (activeTarget?.getAttribute("data-tooltip-trigger") === "click") {
      return;
    }
    if (target.getAttribute("data-tooltip-trigger") === "click") {
      return;
    }
    if (event.relatedTarget instanceof Node && target.contains(event.relatedTarget)) {
      return;
    }
    if (pendingTarget === target) {
      pendingTarget = null;
    }
    clearShowTimer();
    scheduleHide();
  });

  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target.closest(".tooltip_target[data-tooltip]") : null;
    if (window.matchMedia("(max-width: 900px)").matches) {
      if (suppressMobileRollTooltip(target)) return;
      if (target?.closest("[data-shop-item], [data-learn-source]")) return;
      if (!(target instanceof HTMLElement)
        || target.dataset.tooltipMode === "card"
        || target.dataset.tooltipMode === "skill-card"
        || target.dataset.tooltipInline === "off") return;
      const interactive = event.target instanceof Element
        ? event.target.closest("button, a, input, select, textarea, form, details")
        : null;
      if (interactive && interactive !== target) return;
      event.preventDefault();
      if (activeCardTarget === target && card.classList.contains("is-visible")) {
        closeCard();
      } else {
        closeCard();
        openCard(target);
      }
      return;
    }
    if (
      !(target instanceof HTMLElement)
      || target.dataset.tooltipMode === "card"
      || target.dataset.tooltipInline === "off"
    ) {
      if (activeTarget?.getAttribute("data-tooltip-trigger") === "click") {
        tooltip.classList.remove("is-visible");
        activeTarget = null;
      }
      return;
    }
    if (target.getAttribute("data-tooltip-trigger") !== "click") {
      if (activeTarget?.getAttribute("data-tooltip-trigger") === "click") {
        tooltip.classList.remove("is-visible");
        activeTarget = null;
      }
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    lastMouseX = event.clientX;
    lastMouseY = event.clientY;
    clearShowTimer();
    if (hideTimeoutId) {
      window.clearTimeout(hideTimeoutId);
      hideTimeoutId = null;
    }
    if (activeTarget === target && tooltip.classList.contains("is-visible")) {
      tooltip.classList.remove("is-visible");
      activeTarget = null;
      return;
    }
    showInlineTooltip(target);
  });

  document.addEventListener("click", (event) => {
    const skillCardTarget = event.target instanceof Element
      ? event.target.closest(".tooltip_target[data-tooltip][data-tooltip-mode='skill-card']")
      : null;
    if (skillCardTarget instanceof HTMLElement) {
      if (suppressMobileRollTooltip(skillCardTarget)) return;
      if (window.matchMedia("(max-width: 900px)").matches
        && skillCardTarget.closest("[data-shop-item], [data-learn-source]")) return;
      const nestedInteractive = event.target instanceof Element
        ? event.target.closest("button, a, input, select, textarea, form, details")
        : null;
      if (nestedInteractive && nestedInteractive !== skillCardTarget) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      openSkillCard(skillCardTarget);
      return;
    }

    const target = event.target instanceof Element
      ? event.target.closest(".tooltip_target[data-tooltip][data-tooltip-mode='card']")
      : null;
    if (target instanceof HTMLElement) {
      if (suppressMobileRollTooltip(target)) return;
      if (window.matchMedia("(max-width: 900px)").matches
        && target.closest("[data-shop-item], [data-learn-source]")) return;
      const nestedInteractive = event.target instanceof Element
        ? event.target.closest("button, a, input, select, textarea, form, details")
        : null;
      if (nestedInteractive && nestedInteractive !== target) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      if (activeCardTarget === target && card.classList.contains("is-visible")) {
        closeCard();
        return;
      }
      closeCard();
      openCard(target);
      return;
    }
  });

  document.addEventListener("click", (event) => {
    if (!window.matchMedia("(max-width: 900px)").matches) return;
    const infoButton = event.target instanceof Element
      ? event.target.closest("[data-shop-tooltip-info]") : null;
    if (infoButton) {
      const row = infoButton.closest("[data-shop-item], [data-learn-source]");
      const source = row?.matches(".tooltip_target[data-tooltip]")
        ? row : row?.querySelector(".tooltip_target[data-tooltip]");
      if (!(source instanceof HTMLElement)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      skillCards.forEach((entry, key) => closeSkillCard(key));
      if (activeCardTarget === source && card.classList.contains("is-visible")) {
        closeCard();
      } else {
        closeCard();
        openCard(source);
      }
      return;
    }
    if (event.target instanceof Element
      && event.target.closest(".floating-tooltip-card, .card-hand__floating")) return;
    const target = event.target instanceof Element
      ? event.target.closest(".tooltip_target[data-tooltip]")
      : null;
    if (target !== activeCardTarget) closeCard();
    skillCards.forEach((entry, key) => {
      if (entry.target !== target) closeSkillCard(key);
    });
    tooltip.classList.remove("is-visible");
    activeTarget = null;
    clearShowTimer();
  }, true);

  window.addEventListener("scroll", () => {
    if (activeTarget) {
      positionTooltip(activeTarget);
    }
  }, true);

  window.addEventListener("resize", () => {
    if (activeTarget) {
      positionTooltip(activeTarget);
    }
    if (activeCardTarget) {
      syncTooltipCardMediaHeight(card);
      syncTooltipCardLayout(card);
      const left = Number.parseFloat(card.style.left || "0");
      const top = Number.parseFloat(card.style.top || "0");
      const clamped = clampCardPosition(left, top);
      card.style.left = `${clamped.left}px`;
      card.style.top = `${clamped.top}px`;
    }
    skillCards.forEach(({ card: skillCard }) => {
      syncFloatingCard(skillCard);
      const clampPosition = typeof skillCard._tooltipClampPosition === "function"
        ? skillCard._tooltipClampPosition
        : ((left, top) => ({ left, top }));
      const left = Number.parseFloat(skillCard.style.left || "0");
      const top = Number.parseFloat(skillCard.style.top || "0");
      const clamped = clampPosition(left, top);
      skillCard.style.left = `${clamped.left}px`;
      skillCard.style.top = `${clamped.top}px`;
    });
  });

  document.addEventListener("mouseleave", () => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    clearShowTimer();
    scheduleHide();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && card.classList.contains("is-visible")) {
      closeCard();
      return;
    }
    if (event.key === "Escape" && skillCards.size) {
      Array.from(skillCards.keys()).forEach((key) => closeSkillCard(key));
    }
  });

  const restorePersistedCard = () => {
    const target = findPersistedCardTarget();
    if (!(target instanceof HTMLElement)) {
      return;
    }
    const preservePosition = (
      card.classList.contains("is-visible")
      && activeCardTarget instanceof HTMLElement
      && buildCardTargetSignature(activeCardTarget) === buildCardTargetSignature(target)
    );
    const previousLeft = preservePosition ? card.style.left : "";
    const previousTop = preservePosition ? card.style.top : "";
    openCard(target, { preservePosition, previousLeft, previousTop });
  };

  restorePersistedCard();
  document.addEventListener("charsheet:partials-applied", restorePersistedCard);
  document.addEventListener("charsheet:partials-applied", () => {
    skillCards.forEach(({ target }, key) => {
      if (!document.body.contains(target)) {
        closeSkillCard(key);
      }
    });
  });
}
