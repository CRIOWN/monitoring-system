import { describe, expect, it } from 'vitest';
import { classificationLabel, parseCommands, repairLabel, safeBranchUrl, formatCommands } from './repairs';

describe('repair configuration and presentation', () => {
  it('keeps command arguments and quoted paths without shell concatenation', () => {
    expect(parseCommands('mvn test\n"C:/Program Files/Python/python.exe" -m pytest')).toEqual([
      ['mvn', 'test'], ['C:/Program Files/Python/python.exe', '-m', 'pytest'],
    ]);
    expect(() => parseCommands('mvn test && git push')).toThrow();
    expect(() => parseCommands('python "unfinished')).toThrow();
    expect(parseCommands(formatCommands([['python','-c','print("a b")']]))).toEqual([['python','-c','print("a b")']]);
  });
  it('distinguishes unknown reports and repair lifecycle states', () => {
    expect(classificationLabel(undefined)).toBe('未分类');
    expect(classificationLabel('business')).toBe('业务拒绝');
    expect(repairLabel('pushed')).toBe('已推送');
    expect(repairLabel('needs_review')).toBe('待确认');
  });
  it('only opens credential-free HTTPS branch links', () => {
    expect(safeBranchUrl('https://github.com/team/repo/tree/codex%2Ffix-a')).toContain('github.com');
    for (const value of ['javascript:alert(1)', 'https://token@github.com/a', 'http://example.com/a']) {
      expect(safeBranchUrl(value)).toBe('');
    }
  });
});
