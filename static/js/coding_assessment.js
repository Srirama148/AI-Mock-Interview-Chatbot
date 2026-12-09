(() => {
    const page = document.querySelector('.coding-assessment-page');
    if (!page) return;

    const editor = document.getElementById('coding-source');
    const language = document.getElementById('coding-language');
    const output = document.querySelector('[data-coding-output]');
    const error = document.querySelector('[data-coding-error]');
    const summary = document.querySelector('[data-coding-test-summary]');
    const results = document.querySelector('[data-coding-test-results]');
    const score = document.querySelector('[data-coding-score]');
    const status = document.querySelector('[data-coding-status]');
    const runButton = document.querySelector('[data-coding-run]');
    const submitButton = document.querySelector('[data-coding-submit]');
    const executionAvailable = page.dataset.executionAvailable === 'true';

    const showUnavailable = () => {
        error.textContent = 'Code execution service unavailable.';
        error.hidden = false;
        status.textContent = '';
    };

    const renderResult = data => {
        error.hidden = true;
        output.textContent = data.output || 'No output.';
        const diagnostic = data.execution_timeout || data.compilation_error || data.runtime_error;
        if (diagnostic) {
            error.textContent = diagnostic;
            error.hidden = false;
        }
        summary.textContent = `Tests passed: ${data.tests_passed} / ${data.tests_total}`;
        score.textContent = `Coding Score: ${data.coding_score}%`;
        results.replaceChildren();
        for (const item of data.results || []) {
            const entry = document.createElement('li');
            entry.textContent = `Test Case ${item.case} - ${item.passed ? 'Passed' : 'Failed'}`;
            results.append(entry);
        }
    };

    const send = async (url, finalSubmission) => {
        if (!executionAvailable) {
            showUnavailable();
            return;
        }
        if (!language.value) {
            error.textContent = 'Unsupported Language.';
            error.hidden = false;
            return;
        }

        const buttons = [runButton, submitButton];
        buttons.forEach(button => { button.disabled = true; });
        status.textContent = finalSubmission ? 'Running final tests...' : 'Compiling and running tests...';
        error.hidden = true;
        try {
            const csrfToken = document.querySelector('[name=csrfmiddlewaretoken]')?.value;
            const response = await fetch(url, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken || '',
                },
                body: JSON.stringify({
                    source_code: editor.value,
                    programming_language: language.value,
                }),
            });
            const data = await response.json();
            if (!response.ok || !data.available) {
                error.textContent = data.error || 'Execution failed.';
                error.hidden = false;
                return;
            }
            renderResult(data);
            if (data.completed && data.redirect_url) window.location.assign(data.redirect_url);
            else status.textContent = 'Compile / Run finished. Your solution has not been submitted.';
        } catch {
            error.textContent = 'Execution Service Unavailable.';
            error.hidden = false;
        } finally {
            buttons.forEach(button => { button.disabled = false; });
        }
    };

    runButton.addEventListener('click', () => send(page.dataset.runUrl, false));
    submitButton.addEventListener('click', () => send(page.dataset.submitUrl, true));
    document.querySelector('[data-coding-clear]').addEventListener('click', () => {
        editor.value = '';
        editor.focus();
    });
})();