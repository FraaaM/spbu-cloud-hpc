(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const CLOUD_LAYERS = [
    { name: "Код и данные приложения", generic: "Бизнес-логика, веб-интерфейс, REST API" },
    { name: "Среда выполнения и зависимости", generic: "Интерпретатор, сервисы автозапуска, библиотеки" },
    { name: "Операционная система и веб-сервер", generic: "Обновления ОС, Nginx, настройка портов" },
    { name: "Виртуализация и серверы", generic: "Гипервизор, выделенные vCPU и RAM" },
    { name: "Сеть, хранилища и дата-центр", generic: "Физические стойки, диски, VPC, публичный IP" }
  ];

  const CLOUD_MODELS = {
    iaas: {
      isLive: true,
      title: "IaaS — Infrastructure as a Service",
      badgeText: "Текущая реализация · Работает на этой ВМ",
      desc: "Именно эта модель реализована в данном задании. Облачный провайдер выделил виртуальную машину, диск и сеть, а мы самостоятельно настроили ОС, Nginx, systemd и Python-сервис.",
      contextLabel: "Фактический стек текущей ВМ",
      examples: "Yandex Compute Cloud, Cloud.ru Evolution, VK Cloud Servers, Amazon EC2",
      cloudManagedFrom: 3
    },
    onprem: {
      isLive: false,
      title: "On-Premises — Локальная инфраструктура",
      badgeText: "Справочное сравнение · Теория",
      desc: "Организация самостоятельно закупает физические серверы, обслуживает дата-центр, сеть, операционные системы и все приложения без участия облачного провайдера.",
      contextLabel: "Примеры использования",
      examples: "Собственная серверная стойка или корпоративный дата-центр компании",
      cloudManagedFrom: 5
    },
    paas: {
      isLive: false,
      title: "PaaS — Platform as a Service",
      badgeText: "Справочное сравнение · Теория",
      desc: "Провайдер берёт на себя серверы, ОС и платформу выполнения. Разработчик загружает только код и данные, не администрируя виртуальные машины и веб-сервер.",
      contextLabel: "Примеры платформ (из лекции 1)",
      examples: "VK Cloud Databases / Cloud Containers, Azure App Service, Google App Engine",
      cloudManagedFrom: 1
    },
    saas: {
      isLive: false,
      title: "SaaS — Software as a Service",
      badgeText: "Справочное сравнение · Теория",
      desc: "Готовое приложение доступно конечному пользователю прямо в браузере. Всю инфраструктуру, обновления, резервирование и безопасность полностью обслуживает провайдер.",
      contextLabel: "Примеры сервисов (из лекции 1)",
      examples: "Google Drive, Office 365, Яндекс 360",
      cloudManagedFrom: 0
    },
    faas: {
      isLive: false,
      title: "FaaS — Function as a Service (Serverless)",
      badgeText: "Справочное сравнение · Теория",
      desc: "Код отдельных функций запускается автоматически в ответ на события (HTTP-запросы, очереди, таймеры) без управления серверами и с оплатой только за время выполнения.",
      contextLabel: "Примеры сервисов (из лекции 1)",
      examples: "AWS Lambda, Yandex Cloud Functions, Google Cloud Functions, Azure Functions",
      cloudManagedFrom: 1
    }
  };

  let autoRefresh = true;
  let refreshTimer = null;
  let selectedModel = "iaas";
  let lastTelemetry = null;

  function formatDuration(seconds) {
    if (seconds == null || Number.isNaN(seconds)) return "—";
    const s = Math.max(0, Math.floor(seconds));
    const days = Math.floor(s / 86400);
    const hours = Math.floor((s % 86400) / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const secs = s % 60;
    if (days > 0) return `${days}д ${hours}ч ${mins}м`;
    if (hours > 0) return `${hours}ч ${mins}м ${secs}с`;
    if (mins > 0) return `${mins}м ${secs}с`;
    return `${secs}с`;
  }

  function formatNumber(n) {
    return new Intl.NumberFormat("ru-RU").format(n);
  }

  function setOnlineState(isOnline, providerName) {
    const pill = $("status-pill");
    const text = $("status-text");
    if (isOnline) {
      pill.classList.remove("offline");
      text.textContent = `ONLINE · ${providerName || "Cloud VM"} · IaaS`;
    } else {
      pill.classList.add("offline");
      text.textContent = "OFFLINE · Нет связи с API";
    }
  }

  async function fetchTelemetry() {
    try {
      const resp = await fetch("/api/info", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      setOnlineState(true, data.cloud_provider);
      $("provider-node").textContent = `${data.cloud_provider} VM`;

      $("metric-cpu").textContent = `${data.cpu_cores} vCPU`;
      $("metric-load").textContent = data.load_average
        ? `Load avg: ${data.load_average.join(" / ")}`
        : "Load avg: н/д (не POSIX)";

      if (data.memory) {
        $("metric-ram").textContent = `${data.memory.used_percent}%`;
        $("bar-ram").style.width = `${Math.min(100, data.memory.used_percent)}%`;
        $("metric-ram-sub").textContent =
          `${formatNumber(Math.round(data.memory.used_mb))} / ${formatNumber(Math.round(data.memory.total_mb))} МБ`;
      } else {
        $("metric-ram").textContent = "н/д";
        $("metric-ram-sub").textContent = "Нет данных /proc/meminfo";
      }

      if (data.disk) {
        $("metric-disk").textContent = `${data.disk.used_percent}%`;
        $("bar-disk").style.width = `${Math.min(100, data.disk.used_percent)}%`;
        $("metric-disk-sub").textContent =
          `${data.disk.used_gb} / ${data.disk.total_gb} ГБ (свободно ${data.disk.free_gb} ГБ)`;
      }

      const vmUptime = data.system_uptime_seconds != null
        ? formatDuration(data.system_uptime_seconds)
        : formatDuration(data.app_uptime_seconds);
      $("metric-uptime").textContent = vmUptime;
      $("metric-requests").textContent =
        `Сервис: ${formatDuration(data.app_uptime_seconds)} · Запросов: ${formatNumber(data.requests_served)}`;

      $("info-provider").textContent = data.cloud_provider;
      $("info-model").textContent = data.service_model;
      $("info-host").textContent = data.hostname;
      $("info-os").textContent = data.os;
      $("info-arch").textContent = `${data.kernel} (${data.arch})`;
      $("info-python").textContent = `Python ${data.python_version}`;
      $("info-time").textContent = data.server_time_utc.replace("T", " ").slice(0, 19) + " UTC";

      const nowLocal = new Date().toLocaleTimeString("ru-RU");
      $("last-updated").textContent = `Обновлено в ${nowLocal}`;

      lastTelemetry = data;
      if (selectedModel === "iaas") {
        renderCloudModel("iaas");
      }
    } catch (_err) {
      setOnlineState(false);
      $("last-updated").textContent = "Ошибка опроса /api/info";
    }
  }

  async function runCompute(limitValue) {
    const btn = $("btn-compute");
    btn.disabled = true;
    btn.textContent = "Вычисляем…";

    const started = performance.now();
    try {
      const resp = await fetch("/api/compute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ limit: Number(limitValue) })
      });
      const rtt = (performance.now() - started).toFixed(1);
      const data = await resp.json();

      if (!resp.ok) {
        $("res-count").textContent = "Ошибка";
        $("res-server-ms").textContent = "—";
        $("res-rtt-ms").textContent = `${rtt} мс`;
        $("res-primes").textContent = data.error || "Некорректный запрос";
        $("res-json").textContent = JSON.stringify(data, null, 2);
        return;
      }

      $("res-count").textContent = formatNumber(data.prime_count);
      $("res-server-ms").textContent = `${data.duration_ms} мс`;
      $("res-rtt-ms").textContent = `${rtt} мс`;
      $("res-primes").textContent = data.largest_primes.map(formatNumber).join(", ");
      $("res-json").textContent = JSON.stringify(data, null, 2);
    } catch (err) {
      $("res-count").textContent = "Ошибка сети";
      $("res-primes").textContent = String(err);
    } finally {
      btn.disabled = false;
      btn.textContent = "Вычислить в облаке";
    }
  }

  function getLiveLayerDetails(info) {
    if (!info) {
      return [
        "server.py · REST API · решето Эратосфена · веб-интерфейс",
        "Python 3 · systemd (cloud-demo.service)",
        "Ubuntu LTS · Nginx reverse proxy (порт 80)",
        "Yandex Compute Cloud · виртуальные vCPU и RAM",
        "VPC · публичный IPv4 · облачный диск · дата-центр"
      ];
    }
    const ramMb = info.memory ? `${Math.round(info.memory.total_mb)} МБ RAM` : "RAM";
    const diskGb = info.disk ? `диск ${info.disk.total_gb} ГБ` : "облачный диск";
    return [
      "server.py · /api/info, /api/compute (решето Эратосфена), UI",
      `Python ${info.python_version} · systemd (cloud-demo.service)`,
      `${info.os} · Nginx reverse proxy (порт 80 → 8000)`,
      `${info.cloud_provider} · ${info.cpu_cores} vCPU · ${ramMb} · ${info.arch}`,
      `VPC · публичный IPv4 · ${diskGb} · хост ${info.hostname}`
    ];
  }

  function selectModelTab(key) {
    selectedModel = CLOUD_MODELS[key] ? key : "iaas";
    const tabs = document.querySelectorAll(".model-tab");
    tabs.forEach((tab) => {
      const isActive = tab.dataset.model === selectedModel;
      tab.classList.toggle("model-tab-active", isActive);
      tab.setAttribute("aria-selected", isActive ? "true" : "false");
    });
    renderCloudModel(selectedModel);
  }

  function renderCloudModel(key) {
    const model = CLOUD_MODELS[key] || CLOUD_MODELS.iaas;
    const totalLayers = CLOUD_LAYERS.length;
    const userLayers = Math.min(totalLayers, Math.max(0, model.cloudManagedFrom));
    const cloudLayers = totalLayers - userLayers;
    const userPct = Math.round((userLayers / totalLayers) * 100);
    const cloudPct = 100 - userPct;

    const card = $("models-card");
    card.classList.toggle("models-card-live", model.isLive);

    const badge = $("model-badge");
    badge.className = `model-badge ${model.isLive ? "model-badge-live" : "model-badge-ref"}`;
    $("model-badge-text").textContent = model.badgeText;

    $("model-heading").textContent = model.title;
    $("model-desc").textContent = model.desc;
    $("model-context-label").textContent = model.contextLabel;

    if (model.isLive && lastTelemetry) {
      $("model-context-value").textContent =
        `${lastTelemetry.cloud_provider} · ${lastTelemetry.hostname} · ${lastTelemetry.os} · ${lastTelemetry.cpu_cores} vCPU · Python ${lastTelemetry.python_version} + Nginx`;
    } else {
      $("model-context-value").textContent = model.examples;
    }

    $("pct-user").textContent = `${userPct}%`;
    $("pct-cloud").textContent = `${cloudPct}%`;
    $("bar-split-user").style.width = `${userPct}%`;
    $("bar-split-cloud").style.width = `${cloudPct}%`;

    $("btn-back-iaas").hidden = model.isLive;
    $("stack-panel-title").textContent = model.isLive
      ? "Слои ответственности текущей ВМ"
      : "Слои ответственности (теория)";
    $("stack-panel-count").textContent = `${userLayers} у клиента · ${cloudLayers} у провайдера`;

    const liveDetails = model.isLive ? getLiveLayerDetails(lastTelemetry) : null;
    const container = $("stack-layers");
    container.innerHTML = "";
    CLOUD_LAYERS.forEach((layer, index) => {
      const isCloud = index >= model.cloudManagedFrom;
      const row = document.createElement("div");
      row.className = `layer-row ${isCloud ? "layer-cloud" : "layer-user"}`;

      const infoBox = document.createElement("div");
      infoBox.className = "layer-info";

      const titleSpan = document.createElement("span");
      titleSpan.className = "layer-name";
      titleSpan.textContent = layer.name;

      const detailSpan = document.createElement("span");
      detailSpan.className = `layer-detail${model.isLive ? " mono" : ""}`;
      detailSpan.textContent = liveDetails ? liveDetails[index] : layer.generic;

      infoBox.appendChild(titleSpan);
      infoBox.appendChild(detailSpan);

      const ownerSpan = document.createElement("span");
      ownerSpan.className = "layer-owner";
      ownerSpan.textContent = isCloud ? "Провайдер" : "Клиент";

      row.appendChild(infoBox);
      row.appendChild(ownerSpan);
      container.appendChild(row);
    });
  }

  function scheduleRefresh() {
    if (refreshTimer) clearInterval(refreshTimer);
    if (autoRefresh) {
      refreshTimer = setInterval(fetchTelemetry, 5000);
    }
  }

  function init() {
    if (localStorage.getItem("cloud-demo-theme") === "light") {
      document.body.classList.add("light");
    }

    $("btn-theme").addEventListener("click", () => {
      document.body.classList.toggle("light");
      const mode = document.body.classList.contains("light") ? "light" : "dark";
      localStorage.setItem("cloud-demo-theme", mode);
    });

    $("btn-refresh").addEventListener("click", () => {
      fetchTelemetry();
    });

    $("btn-auto").addEventListener("click", () => {
      autoRefresh = !autoRefresh;
      $("auto-label").textContent = autoRefresh ? "ВКЛ" : "ВЫКЛ";
      scheduleRefresh();
    });

    const limitInput = $("limit-input");
    const chips = document.querySelectorAll(".chip");
    chips.forEach((chip) => {
      chip.addEventListener("click", () => {
        const val = chip.dataset.limit;
        limitInput.value = val;
        chips.forEach((c) => c.classList.toggle("chip-active", c === chip));
        runCompute(val);
      });
    });

    $("compute-form").addEventListener("submit", (event) => {
      event.preventDefault();
      chips.forEach((c) => c.classList.toggle("chip-active", c.dataset.limit === limitInput.value));
      runCompute(limitInput.value);
    });

    const tabs = document.querySelectorAll(".model-tab");
    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        selectModelTab(tab.dataset.model);
      });
    });

    $("btn-back-iaas").addEventListener("click", () => {
      selectModelTab("iaas");
    });

    selectModelTab("iaas");
    fetchTelemetry();
    runCompute(limitInput.value);
    scheduleRefresh();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
