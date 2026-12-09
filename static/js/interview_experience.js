(() => {
    const page = document.querySelector('.interview-page');
    if (!page) {
        return;
    }

    let allowNavigation = false;
    const isInProgress = page.dataset.interviewInProgress === 'IN_PROGRESS';

    const countdown = document.querySelector('[data-interview-countdown]');
    const initialSeconds = Number(page.dataset.remainingSeconds);
    if (countdown && Number.isFinite(initialSeconds) && initialSeconds >= 0) {
        const deadline = performance.now() + initialSeconds * 1000;
        const warning = document.querySelector('[data-time-warning]');
        const updateCountdown = () => {
            const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
            countdown.textContent = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
            if (warning && seconds <= 300 && seconds > 0) warning.hidden = false;
            if (seconds === 0) {
                const notice = document.querySelector('[data-time-expired-message]');
                if (notice) notice.hidden = false;
                window.location.reload();
            }
        };
        updateCountdown();
        window.setInterval(updateCountdown, 1000);
    }

    document.querySelectorAll('.interview-page a').forEach(link => {
        link.addEventListener('click', () => {
            const target = new URL(link.href, window.location.href);
            if (target.pathname === window.location.pathname && target.searchParams.has('question')) {
                allowNavigation = true;
            }
        });
    });

    document.querySelectorAll('[data-interview-submit]').forEach(form => {
        form.addEventListener('submit', event => {
            const answer = form.querySelector('textarea[name="answer"]');
            const error = document.getElementById('answer-error');
            if (answer && !answer.value.trim()) {
                event.preventDefault();
                if (error) {
                    error.textContent = 'Enter an answer before submitting.';
                }
                answer.focus();
                return;
            }

            allowNavigation = true;
            form.querySelectorAll('button[type="submit"]').forEach(button => {
                button.disabled = true;
                button.setAttribute('aria-busy', 'true');
                button.querySelector('.submit-label')?.classList.add('d-none');
                button.querySelector('.submit-loading')?.classList.remove('d-none');
            });
            const status = form.querySelector('[data-submit-status]');
            if (status) {
                status.textContent = 'Your answer is being evaluated.';
            }
        });
    });

    if (isInProgress) {
        window.addEventListener('beforeunload', event => {
            if (!allowNavigation) {
                event.preventDefault();
                event.returnValue = 'Your interview is still in progress. Are you sure you want to leave?';
            }
        });
    }

    document.getElementById('latest-chat-turn')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
})();