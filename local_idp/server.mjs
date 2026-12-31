import { Provider } from 'oidc-provider';
import { randomBytes } from 'node:crypto';

const accounts = {
  'demo-observer': ['Демо наблюдатель', 'observer@example.test'],
  'demo-teacher': ['Демо преподаватель', 'teacher@example.test'],
  'demo-admin': ['Демо администратор', 'admin@example.test'],
  'demo-head-department': ['Демо заведующий кафедрой', 'head-department@example.test'],
  'demo-head-school': ['Демо руководитель школы', 'head-school@example.test'],
};
const provider = new Provider('http://127.0.0.1:9000', {
  clients: [{
    client_id: 'teacher-observations-local',
    client_secret: 'local-demo-client-secret',
    grant_types: ['authorization_code'],
    response_types: ['code'],
    redirect_uris: ['http://127.0.0.1:8000/auth/callback'],
    post_logout_redirect_uris: ['http://127.0.0.1:8000/app/'],
    token_endpoint_auth_method: 'client_secret_basic',
  }],
  cookies: { keys: [randomBytes(32).toString('hex')] },
  pkce: { required: () => true },
  claims: { openid: ['sub'], profile: ['name'], email: ['email', 'email_verified'] },
  features: { devInteractions: { enabled: true }, rpInitiatedLogout: { enabled: true } },
  async findAccount(ctx, id) {
    if (!Object.hasOwn(accounts, id)) return undefined;
    const [name, email] = accounts[id];
    return { accountId: id, async claims() { return { sub: id, name, email, email_verified: true }; } };
  },
});
provider.listen(9000, '127.0.0.1', () => console.log('Local educational OpenID provider: http://127.0.0.1:9000'));
