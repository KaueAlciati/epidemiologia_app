document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".risk-slider").forEach((slider) => {
    const input = slider.querySelector('input[type="range"]');
    const marks = Array.from(slider.querySelectorAll(".risk-scale b"));
    if (!input || marks.length === 0) return;

    const sync = () => {
      marks.forEach((mark, index) => {
        mark.classList.toggle("active", index + 1 === Number(input.value));
      });
    };

    input.addEventListener("input", sync);
    sync();
  });

  const canvas = document.getElementById("weeklyChart");
  if (!canvas) return;

  const labels = JSON.parse(canvas.dataset.labels || "[]");
  const dengue = JSON.parse(canvas.dataset.dengue || "[]");
  const covid = JSON.parse(canvas.dataset.covid || "[]");
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  const pad = { left: 42, right: 22, top: 22, bottom: 34 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const maxValue = Math.max(1, ...dengue, ...covid);

  ctx.clearRect(0, 0, width, height);
  ctx.font = "13px Arial";
  ctx.lineWidth = 1;

  for (let i = 0; i <= 8; i += 1) {
    const y = pad.top + (innerH / 8) * i;
    ctx.strokeStyle = "#e6edf4";
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
  }

  labels.forEach((label, index) => {
    const x = pad.left + (innerW / Math.max(labels.length - 1, 1)) * index;
    ctx.strokeStyle = "#edf2f7";
    ctx.beginPath();
    ctx.moveTo(x, pad.top);
    ctx.lineTo(x, height - pad.bottom);
    ctx.stroke();
    ctx.fillStyle = "#667085";
    ctx.textAlign = "center";
    ctx.fillText(label, x, height - 10);
  });

  const plot = (series, color) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.beginPath();
    series.forEach((value, index) => {
      const x = pad.left + (innerW / Math.max(series.length - 1, 1)) * index;
      const y = pad.top + innerH - (value / maxValue) * innerH;
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    series.forEach((value, index) => {
      const x = pad.left + (innerW / Math.max(series.length - 1, 1)) * index;
      const y = pad.top + innerH - (value / maxValue) * innerH;
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = color;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    });
  };

  plot(dengue, "#0b5da8");
  plot(covid, "#5d6f7a");
});
