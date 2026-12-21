# Except-pass audit (bit85, regenerated bit86)

Every `except: pass` site in src/ja, audited per site. Bit85 widened the
gate detector to comment-annotated forms (AST total 120); bit86 widened it
again to same-line forms (`except OSError: pass`, setupguide.py:123 was
the one site still hiding) and the gate now cross-checks the detector
against an independent AST count on every run, so the two cannot drift
apart silently. Bit86 also converted 16 broad guards to recorded logging
(applylinks, cdp_a11y, docforms, hosts, mail, portal, selfupdate x3,
web/app, web/extract, web/formanswers, web/reset, workerroute x3), so
the audited total falls 120 -> 104 and the baseline may only fall from
there. Justification categories: cleanup/best-effort OS call (failure
leaves prior state intact), parse/validation fallback (caller uses a
default), timeout/process best-effort (bounded wait already expired),
broad guard (caller has an explicit fallback; broad guards are the
reduction queue).

| File:line | Exception | Justification | Source |
|---|---|---|---|
| src/ja/db.py:249 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/desktop.py:111 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/desktop_app.py:235 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:479 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:757 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:808 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:825 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:837 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/desktop_launch.py:880 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/downloads.py:218 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:134 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:136 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/extension_place.py:222 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:224 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/extension_place.py:286 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/extension_place.py:442 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:864 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/formcheck.py:417 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001,S110 - look again anyway` |
| src/ja/formcheck.py:425 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001,S110 - audit what is there` |
| src/ja/formcheck.py:428 | StopIteration | parse/validation fallback | `except StopIteration:` |
| src/ja/formcheck.py:438 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - a page that will not be drawn whole` |
| src/ja/forms.py:842 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001` |
| src/ja/forms.py:1197 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001,S110 - still there: the caller copes` |
| src/ja/forms.py:1203 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - no banner, or the page is still loading` |
| src/ja/forms.py:1332 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the form is already opening over the button` |
| src/ja/forms.py:1371 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - a busy page is still usable` |
| src/ja/forms.py:1375 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - mid-navigation: inspect will see` |
| src/ja/forms.py:1416 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - an empty list stays empty` |
| src/ja/forms.py:2158 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - geometry is best-effort; crop checks bounds` |
| src/ja/forms.py:2233 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - confirmation is best-effort` |
| src/ja/forms.py:2667 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - nothing is showing` |
| src/ja/forms.py:2697 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - evidence, not a condition` |
| src/ja/hosts.py:215 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:683 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/hosts.py:691 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/hosts.py:716 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/hosts.py:730 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/hosts.py:746 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/hosts.py:805 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:815 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:859 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:871 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:896 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:940 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:1267 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:1411 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/interact.py:48 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - off-screen controls still fill` |
| src/ja/interact.py:52 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - hover is manners, not a condition` |
| src/ja/interact.py:57 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001` |
| src/ja/interact.py:76 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - some editors refuse clearing` |
| src/ja/library.py:208 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/mail.py:630 | (imaplib.IMAP4.error, OSError) | broad guard: caller has fallback path (reduction queue) | `except (imaplib.IMAP4.error, OSError):` |
| src/ja/mail.py:815 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/netguard.py:122 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/onboard.py:942 | (TypeError, ValueError) | parse/validation fallback | `except (TypeError, ValueError):` |
| src/ja/portal.py:262 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - mid-redraw: look again` |
| src/ja/portal.py:676 | (TimeoutError, ValueError) | timeout/process best-effort | `except (TimeoutError, ValueError):` |
| src/ja/portal.py:707 | Error | broad guard: caller has fallback path (reduction queue) | `except Error:` |
| src/ja/release.py:196 | (ValueError, OSError) | parse/validation fallback | `except (ValueError, OSError):` |
| src/ja/screening.py:1317 | (sqlite3.Error, OSError, AttributeError, TypeError, ValueError) | parse/validation fallback | `except (sqlite3.Error, OSError, AttributeError, TypeError, ValueError):` |
| src/ja/setup.py:61 | (ValueError, TypeError) | parse/validation fallback | `except (ValueError, TypeError):` |
| src/ja/setupguide.py:123 | OSError | cleanup/best-effort OS call | `except OSError: pass` |
| src/ja/stage.py:17 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/structure.py:475 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/app.py:57 | ValueError | parse/validation fallback | `except ValueError:  # no candidate yet` |
| src/ja/web/desk.py:192 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/extract.py:161 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/fresh.py:112 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/handoff.py:210 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001,S110 - prepared answers stand if unsure` |
| src/ja/web/handoff.py:429 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:432 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:460 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/web/handoff.py:465 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:520 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:596 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/web/handoff.py:602 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:` |
| src/ja/web/handoff.py:1082 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:1432 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/handoff.py:1589 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - memory never stops a fill` |
| src/ja/web/handoff.py:1602 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - memory never stops a fill` |
| src/ja/web/handoff.py:1653 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:1675 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the graph never stops a fill` |
| src/ja/web/handoff.py:1679 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the record never stops a form being filled` |
| src/ja/web/handoff.py:1708 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the record never stops a form being filled` |
| src/ja/web/handoff.py:1849 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/web/handoff.py:1933 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the record never stops an application being marked sent` |
| src/ja/web/handoff.py:2036 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - the record never blocks the form` |
| src/ja/web/handoff.py:2137 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/web/handoff.py:2239 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/sources.py:656 | (URLError, ValueError, TimeoutError, OSError) | timeout/process best-effort | `except (URLError, ValueError, TimeoutError, OSError):` |
| src/ja/web/tasks.py:155 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/web/tasks.py:163 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/web/tasks.py:234 | (ValueError, sqlite3.Error) | parse/validation fallback | `except (ValueError, sqlite3.Error):` |
| src/ja/web/tasks.py:287 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/tasks.py:576 | (ValueError, sqlite3.Error) | parse/validation fallback | `except (ValueError, sqlite3.Error):` |
| src/ja/web/tasks.py:617 | (ValueError, sqlite3.Error, OSError) | parse/validation fallback | `except (ValueError, sqlite3.Error, OSError):` |
| src/ja/web/tasks.py:650 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - the queue never stops the worker` |
| src/ja/web/tasks.py:670 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110` |
| src/ja/web/tasks.py:746 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass` |
| src/ja/web/tasks.py:750 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass` |
| src/ja/web/tasks.py:757 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001, S110` |
| src/ja/web/tasks.py:782 | Exception | broad guard: caller has fallback path (reduction queue) | `except Exception:  # noqa: BLE001 - only a head start; the page works it out itself` |
| src/ja/workerroute.py:389 | (OSError, ValueError) | parse/validation fallback | `except (OSError, ValueError):` |
| src/ja/writer/llm.py:236 | json.JSONDecodeError | parse/validation fallback | `except json.JSONDecodeError:` |

Total audited: 104. Reduction queue: broad guards first, then
per-file clusters in web/handoff.py, hosts.py, web/tasks.py, forms.py.
UNPROVEN: runtime frequency of each swallow on owner machines.
