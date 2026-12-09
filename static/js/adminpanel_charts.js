function drawAdminChart(canvasId, dataId, type, datasetLabel, valueKey = 'value', options = {}) {
    const canvas = document.getElementById(canvasId);
    const dataNode = document.getElementById(dataId);
    if (!canvas || !dataNode || typeof Chart === 'undefined') {
        return;
    }
    const rows = JSON.parse(dataNode.textContent);
    new Chart(canvas, {
        type,
        data: {
            labels: rows.map(row => row.label),
            datasets: [{
                label: datasetLabel,
                data: rows.map(row => row[valueKey]),
                backgroundColor: options.colors || ['#24745a', '#cf6849', '#d7a72d', '#4f7d9b', '#78905b', '#9b6d45'],
                borderColor: type === 'line' ? '#24745a' : undefined,
                fill: type === 'line',
                tension: type === 'line' ? 0.25 : 0,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: type === 'doughnut' ? {} : { y: { beginAtZero: true, ...(options.scoreScale ? { max: 10 } : {}) } },
        },
    });
}

drawAdminChart('interviews-status-chart', 'analytics-status-data', 'doughnut', 'Interviews');
drawAdminChart('interviews-role-chart', 'analytics-role-data', 'bar', 'Interviews');
drawAdminChart('interviews-difficulty-chart', 'analytics-difficulty-data', 'bar', 'Interviews');
drawAdminChart('category-score-chart', 'analytics-category-score-data', 'bar', 'Average score', 'value', { scoreScale: true });
drawAdminChart('interview-activity-chart', 'analytics-activity-data', 'line', 'Interviews');
drawAdminChart('question-category-chart', 'question-category-chart-data', 'doughnut', 'Questions');
drawAdminChart('question-difficulty-chart', 'question-difficulty-chart-data', 'bar', 'Questions');
drawAdminChart('question-domain-chart', 'question-domain-chart-data', 'bar', 'Questions');