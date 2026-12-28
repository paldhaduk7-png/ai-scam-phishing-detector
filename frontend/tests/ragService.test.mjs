import assert from 'node:assert/strict';
import test from 'node:test';

// Pure logic mirrors/tests using dynamic import of ragService helpers via node
// Wait: ragService imports axios; test pure URL allowlist and error classifier directly
const { isTrustedCitationUrl, classifyRagError, TRUSTED_CITATION_HOSTS } = await import(
  '../src/services/ragService.js'
);

test('isTrustedCitationUrl allows only official HTTPS knowledge base hosts', () => {
  assert.equal(TRUSTED_CITATION_HOSTS.has('www.cert-in.org.in'), true);
  assert.equal(TRUSTED_CITATION_HOSTS.has('cert-in.org.in'), true);
  assert.equal(TRUSTED_CITATION_HOSTS.has('www.rbi.org.in'), true);

  assert.equal(isTrustedCitationUrl('https://www.cert-in.org.in/PDF/CSH_Booklet25.pdf'), true);
  assert.equal(isTrustedCitationUrl('https://cert-in.org.in/PDF/AI_booklet.pdf'), true);
  assert.equal(
    isTrustedCitationUrl('https://www.rbi.org.in/commonman/Upload/english/Content/PDFs/English%20BEAWARE.pdf'),
    true
  );

  // Reject HTTP, javascript:, phishing domains, and malformed URLs
  assert.equal(isTrustedCitationUrl('http://www.cert-in.org.in/PDF/CSH_Booklet25.pdf'), false);
  assert.equal(isTrustedCitationUrl('javascript:alert(1)'), false);
  assert.equal(isTrustedCitationUrl('https://fake-rbi.org.in/scam.pdf'), false);
  assert.equal(isTrustedCitationUrl('https://evil.example/login'), false);
  assert.equal(isTrustedCitationUrl(null), false);
  assert.equal(isTrustedCitationUrl('not a url'), false);
});

test('classifyRagError handles cancel, timeout, network, 429 Retry-After, 401, 404, 503, 504', () => {
  assert.equal(classifyRagError({ code: 'ERR_CANCELED' }).code, 'canceled');
  assert.equal(classifyRagError({ code: 'ECONNABORTED', message: 'timeout exceeded' }).code, 'timeout');
  assert.equal(classifyRagError({ message: 'Network Error' }).code, 'network');

  const rlWithHeader = classifyRagError({
    response: { status: 429, headers: { 'retry-after': '42' } },
  });
  assert.equal(rlWithHeader.code, 'rate_limited');
  assert.equal(rlWithHeader.retryAfterSeconds, 42);
  assert.match(rlWithHeader.message, /42s/);

  assert.equal(classifyRagError({ response: { status: 401, headers: {} } }).code, 'unauthorized');
  assert.equal(classifyRagError({ response: { status: 404, headers: {} } }).code, 'not_found');
  assert.equal(classifyRagError({ response: { status: 503, headers: {} } }).code, 'unavailable');
  assert.equal(classifyRagError({ response: { status: 504, headers: {} } }).code, 'timeout');
  assert.equal(classifyRagError({ response: { status: 500, headers: {} } }).code, 'error');
});
