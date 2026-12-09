document.addEventListener('DOMContentLoaded', () => {
    const passwordButtons = document.querySelectorAll('[data-password-target]');

    passwordButtons.forEach((button) => {
        button.addEventListener('click', () => {
            const passwordInput = document.getElementById(button.dataset.passwordTarget);
            if (!passwordInput) {
                return;
            }

            const showPassword = passwordInput.type === 'password';
            passwordInput.type = showPassword ? 'text' : 'password';
            button.setAttribute('aria-pressed', String(showPassword));
            button.setAttribute('aria-label', showPassword ? 'Hide password' : 'Show password');
            button.querySelector('i').className = showPassword
                ? 'fa-solid fa-eye-slash'
                : 'fa-solid fa-eye';
        });
    });

    const registrationForm = document.querySelector('.register-form');
    const password = document.getElementById('id_password1');
    const confirmation = document.getElementById('id_password2');

    if (!registrationForm || !password || !confirmation) {
        return;
    }

    const validatePasswordMatch = () => {
        confirmation.setCustomValidity(
            confirmation.value && confirmation.value !== password.value
                ? 'Passwords do not match.'
                : '',
        );
    };

    password.addEventListener('input', validatePasswordMatch);
    confirmation.addEventListener('input', validatePasswordMatch);
    registrationForm.addEventListener('submit', validatePasswordMatch);
});