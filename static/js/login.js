document.addEventListener('DOMContentLoaded', () => {
    const passwordInput = document.querySelector('#id_password');
    const toggleButton = document.querySelector('.password-toggle');

    if (!passwordInput || !toggleButton) {
        return;
    }

    toggleButton.addEventListener('click', () => {
        const showPassword = passwordInput.type === 'password';
        passwordInput.type = showPassword ? 'text' : 'password';
        toggleButton.setAttribute('aria-pressed', String(showPassword));
        toggleButton.setAttribute('aria-label', showPassword ? 'Hide password' : 'Show password');
        toggleButton.querySelector('i').className = showPassword
            ? 'fa-solid fa-eye-slash'
            : 'fa-solid fa-eye';
    });
});