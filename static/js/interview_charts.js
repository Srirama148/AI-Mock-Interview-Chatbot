function renderInterviewChart(canvasId, dataId, chartType, datasetLabel, colors, showTimeline) {
    const canvas = document.getElementById(canvasId);
    const dataElement = document.getElementById(dataId);
    if (!canvas || !dataElement || typeof Chart === 'undefined') {
        return;
    }

    const chartData = JSON.parse(dataElement.textContent);
    new Chart(canvas, {
        type: chartType,
        data: {
            labels: chartData.map(item => item.label),
            datasets: [{
                label: datasetLabel,
                data: chartData.map(item => item.score),
                backgroundColor: colors,
                borderColor: showTimeline ? '#24745a' : undefined,
                fill: showTimeline,
                tension: showTimeline ? 0.25 : 0,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { y: { min: 0, max: 10 } },
        },
    });
}

renderInterviewChart(
    'performance-chart',
    'performance-chart-data',
    'line',
    'Overall score',
    'rgba(36, 116, 90, 0.18)',
    true,
);
renderInterviewChart(
    'category-chart',
    'category-chart-data',
    'bar',
    'Average score',
    ['#24745a', '#cf6849', '#d7a72d', '#4f7d9b'],
    false,
);
renderInterviewChart(
    'result-category-chart',
    'result-category-chart-data',
    'bar',
    'Average score',
    ['#24745a', '#cf6849', '#d7a72d', '#4f7d9b'],
    false,
);