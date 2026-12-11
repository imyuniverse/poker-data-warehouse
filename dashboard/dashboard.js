"use strict";

const data = JSON.parse(document.querySelector("#dashboard-data").textContent);
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("en-US");
const metricPercent = new Intl.NumberFormat("en-US", {
  style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const bandPercent = new Intl.NumberFormat("en-US", {
  style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1,
});

function textElement(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function median(group) {
  return group.median_roi === null ? "—" : metricPercent.format(group.median_roi / 100);
}

function profitable(group) {
  return group.players === 0 ? "—" : metricPercent.format(group.profitable_players / group.players);
}

const samples = [data.overall, ...data.groupings.flatMap((grouping) => grouping.groups)];
const maxShare = Math.max(0, ...samples.filter((group) => group.players > 0)
  .flatMap((group) => group.bins.map((count) => count / group.players)));
const axisLimit = Math.max(1, Math.ceil(maxShare * 5)) * 20;

const axis = document.createElement("div");
axis.className = "axis-scale";
for (let step = 0; step <= 4; step += 1) {
  const tick = textElement("span", number.format(axisLimit * step / 4) + "%", "axis-tick");
  tick.style.left = step * 25 + "%";
  axis.append(tick);
}
byId("axis").append(axis);

const summary = [
  ["All players", number.format(data.overall.players)],
  ["Median ROI", median(data.overall)],
  ["Profitable players", profitable(data.overall)],
];
for (const [label, value] of summary) {
  const item = document.createElement("div");
  item.className = "metric";
  item.append(textElement("dt", label), textElement("dd", value));
  byId("summary").append(item);
}

let activeDimension = 0;
const groupingButtons = byId("groupings");
const groupSelect = byId("cohort-select");
const rows = byId("cohort-rows");

function showDistribution() {
  const selection = Number(groupSelect.value);
  const group = selection < 0 ? data.overall : data.groupings[activeDimension].groups[selection];
  rows.querySelectorAll("button").forEach((button, index) => {
    button.setAttribute("aria-pressed", String(index === selection));
  });
  byId("chart-sample").textContent = group.players === 0
    ? "No players in this group."
    : number.format(group.players) + (group.players === 1 ? " player" : " players");
  byId("chart").hidden = group.players === 0;
  const bins = byId("bins");
  bins.replaceChildren();
  if (group.players === 0) return;

  data.roi_bands.forEach((band, index) => {
    const count = group.bins[index];
    const share = count / group.players;
    const row = document.createElement("li");
    row.className = "bin";
    const track = document.createElement("span");
    track.className = "bin-track";
    track.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span");
    fill.className = band.negative ? "bin-fill bin-negative" : "bin-fill";
    fill.style.setProperty("--fill", (share * 10000 / axisLimit) + "%");
    track.append(fill);
    const players = textElement("span", number.format(count), "bin-count");
    players.append(textElement("span", count === 1 ? " player" : " players", "visually-hidden"));
    row.append(textElement("span", band.label, "bin-label"), track,
      textElement("span", bandPercent.format(share), "bin-share"), players);
    bins.append(row);
  });
}

function showGrouping() {
  const grouping = data.groupings[activeDimension];
  byId("group-column").textContent = grouping.column_label;
  byId("cohort-caption").textContent = "Player performance grouped by " + grouping.column_label.toLowerCase();
  groupingButtons.querySelectorAll("button").forEach((button, index) => {
    button.setAttribute("aria-pressed", String(index === activeDimension));
  });

  groupSelect.replaceChildren(new Option(data.overall.label, "-1"));
  rows.replaceChildren();
  grouping.groups.forEach((group, index) => {
    groupSelect.append(new Option(group.label, index));
    const row = document.createElement("tr");
    const header = document.createElement("th");
    header.scope = "row";
    const button = textElement("button", group.label, "cohort-button");
    button.type = "button";
    button.addEventListener("click", () => {
      groupSelect.value = index;
      showDistribution();
    });
    header.append(button);
    row.append(header, textElement("td", number.format(group.players)),
      textElement("td", median(group)), textElement("td", profitable(group)));
    rows.append(row);
  });
  showDistribution();
}

data.groupings.forEach((grouping, index) => {
  const button = textElement("button", grouping.label);
  button.type = "button";
  button.addEventListener("click", () => {
    if (activeDimension === index) return;
    activeDimension = index;
    showGrouping();
  });
  groupingButtons.append(button);
});
groupSelect.addEventListener("change", showDistribution);
showGrouping();
