const params = new URLSearchParams(location.search);
const next = params.get('next');
const loginLink = document.querySelector('#login-link');
if (next) loginLink.href = `/auth/login?next=${encodeURIComponent(next)}`;

const notice = document.querySelector('#login-notice');
if (params.get('signed-out')) {
  notice.textContent = 'You have been signed out.';
  notice.hidden = false;
}
if (params.get('error') === 'not-allowed') {
  notice.textContent = 'This account does not have access to this library.';
  notice.classList.add('error'); notice.hidden = false;
}
if (params.get('error') === 'oauth') {
  notice.textContent = 'Sign-in could not be completed. Please try again.';
  notice.classList.add('error'); notice.hidden = false;
}
