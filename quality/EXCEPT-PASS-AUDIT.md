# Except-pass audit (bit85)

Every `except: pass` site in src/ja, audited per site. Gate regex in
scripts/quality_gate.py counts only comment-free forms (73 at bit84); AST finds
120 sites total including comment-annotated forms. Bit85 widens the gate
detector to all forms so none hide behind a comment; baseline is the audited
total and may only fall. Justification categories: cleanup/best-effort OS call
(failure leaves prior state intact), parse/validation fallback (caller uses a
default), timeout/process best-effort (bounded wait already expired), broad
guard (caller has an explicit fallback; broad guards are the reduction queue).

| File:line | Exception | Justification | Source |
|---|---|---|---|
| src/ja/applylinks.py:47 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - fall back to the company name` |
| src/ja/cdp_a11y.py:182 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001` |
| src/ja/db.py:249 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/desktop.py:111 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/desktop_app.py:235 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:479 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:757 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:837 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:880 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:808 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/desktop_launch.py:825 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/docforms.py:299 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - unreadable is the finding` |
| src/ja/downloads.py:218 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:136 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/extension_place.py:224 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/extension_place.py:864 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/extension_place.py:134 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:222 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/extension_place.py:286 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/extension_place.py:442 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/formcheck.py:428 | StopIteration | parse/validation fallback | `except StopIteration:` |
| src/ja/formcheck.py:438 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - a page that will not be drawn whole` |
| src/ja/formcheck.py:425 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001,S110 - audit what is there` |
| src/ja/formcheck.py:417 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001,S110 - look again anyway` |
| src/ja/forms.py:1203 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - no banner, or the page is still loading` |
| src/ja/forms.py:1371 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - a busy page is still usable` |
| src/ja/forms.py:1375 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - mid-navigation: inspect will see` |
| src/ja/forms.py:842 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001` |
| src/ja/forms.py:2158 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - geometry is best-effort; crop checks bounds` |
| src/ja/forms.py:2697 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - evidence, not a condition` |
| src/ja/forms.py:1332 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the form is already opening over the button` |
| src/ja/forms.py:1416 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - an empty list stays empty` |
| src/ja/forms.py:2233 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - confirmation is best-effort` |
| src/ja/forms.py:2667 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - nothing is showing` |
| src/ja/forms.py:1197 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001,S110 - still there: the caller copes` |
| src/ja/hosts.py:688 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/hosts.py:802 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:812 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:868 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:893 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:1264 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:1309 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110` |
| src/ja/hosts.py:212 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:680 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/hosts.py:713 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/hosts.py:743 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/hosts.py:856 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:937 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/hosts.py:727 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/hosts.py:1408 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/interact.py:48 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - off-screen controls still fill` |
| src/ja/interact.py:52 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - hover is manners, not a condition` |
| src/ja/interact.py:76 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - some editors refuse clearing` |
| src/ja/interact.py:57 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001` |
| src/ja/library.py:208 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/mail.py:812 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/mail.py:762 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - never worth failing the inbox check for` |
| src/ja/mail.py:627 | (imaplib.IMAP4.error, OSError) | cleanup/best-effort OS call | `except (imaplib.IMAP4.error, OSError):` |
| src/ja/netguard.py:122 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/onboard.py:942 | (TypeError, ValueError) | parse/validation fallback | `except (TypeError, ValueError):` |
| src/ja/portal.py:571 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - a missing picture never hides the real reason` |
| src/ja/portal.py:259 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - mid-redraw: look again` |
| src/ja/portal.py:673 | (TimeoutError, ValueError) | parse/validation fallback | `except (TimeoutError, ValueError):` |
| src/ja/portal.py:704 | Error | broad guard: caller has fallback path (reviewed bit85) | `except Error:` |
| src/ja/release.py:196 | (ValueError, OSError) | cleanup/best-effort OS call | `except (ValueError, OSError):` |
| src/ja/screening.py:1317 | (sqlite3.Error, OSError, AttributeError, TypeError, ValueError) | cleanup/best-effort OS call | `except (sqlite3.Error, OSError, AttributeError, TypeError, ValueError):` |
| src/ja/selfupdate.py:85 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/selfupdate.py:210 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/selfupdate.py:473 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/setup.py:61 | (ValueError, TypeError) | parse/validation fallback | `except (ValueError, TypeError):` |
| src/ja/setupguide.py:123 | OSError | cleanup/best-effort OS call | `except OSError: pass` |
| src/ja/stage.py:17 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/structure.py:475 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/app.py:45 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - no candidate yet` |
| src/ja/web/app.py:54 | ValueError | parse/validation fallback | `except ValueError:  # no candidate yet` |
| src/ja/web/desk.py:192 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/extract.py:158 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/extract.py:197 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001` |
| src/ja/web/formanswers.py:96 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - a half-set-up folder: show what there is` |
| src/ja/web/fresh.py:112 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/handoff.py:210 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001,S110 - prepared answers stand if unsure` |
| src/ja/web/handoff.py:432 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:460 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/web/handoff.py:520 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:596 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/web/handoff.py:602 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:` |
| src/ja/web/handoff.py:1589 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - memory never stops a fill` |
| src/ja/web/handoff.py:1602 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - memory never stops a fill` |
| src/ja/web/handoff.py:1679 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the record never stops a form being filled` |
| src/ja/web/handoff.py:1708 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the record never stops a form being filled` |
| src/ja/web/handoff.py:1849 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/web/handoff.py:1933 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the record never stops an application being marked sent` |
| src/ja/web/handoff.py:2036 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the record never blocks the form` |
| src/ja/web/handoff.py:465 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:1675 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - the graph never stops a fill` |
| src/ja/web/handoff.py:2137 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/web/handoff.py:2239 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/handoff.py:1082 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:1653 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:429 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/handoff.py:1432 | ValueError | parse/validation fallback | `except ValueError:` |
| src/ja/web/reset.py:124 | sqlite3.Error | broad guard: caller has fallback path (reviewed bit85) | `except sqlite3.Error:` |
| src/ja/web/sources.py:656 | (URLError, ValueError, TimeoutError, OSError) | cleanup/best-effort OS call | `except (URLError, ValueError, TimeoutError, OSError):` |
| src/ja/web/tasks.py:163 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/web/tasks.py:234 | (ValueError, sqlite3.Error) | parse/validation fallback | `except (ValueError, sqlite3.Error):` |
| src/ja/web/tasks.py:576 | (ValueError, sqlite3.Error) | parse/validation fallback | `except (ValueError, sqlite3.Error):` |
| src/ja/web/tasks.py:617 | (ValueError, sqlite3.Error, OSError) | cleanup/best-effort OS call | `except (ValueError, sqlite3.Error, OSError):` |
| src/ja/web/tasks.py:782 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - only a head start; the page works it out itself` |
| src/ja/web/tasks.py:155 | subprocess.TimeoutExpired | timeout/process best-effort | `except subprocess.TimeoutExpired:` |
| src/ja/web/tasks.py:746 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass` |
| src/ja/web/tasks.py:750 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - no candidate yet, or a locked file: next pass` |
| src/ja/web/tasks.py:757 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110` |
| src/ja/web/tasks.py:287 | OSError | cleanup/best-effort OS call | `except OSError:` |
| src/ja/web/tasks.py:650 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110 - the queue never stops the worker` |
| src/ja/web/tasks.py:670 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001, S110` |
| src/ja/workerroute.py:103 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - no trait store, fall through to the file` |
| src/ja/workerroute.py:327 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - pacing memory above still holds` |
| src/ja/workerroute.py:385 | (OSError, ValueError) | cleanup/best-effort OS call | `except (OSError, ValueError):` |
| src/ja/workerroute.py:398 | Exception | broad guard: caller has fallback path (reviewed bit85) | `except Exception:  # noqa: BLE001 - defaults below are honest` |
| src/ja/writer/llm.py:236 | json.JSONDecodeError | parse/validation fallback | `except json.JSONDecodeError:` |

Total audited: 120. Reduction queue: broad guards first, then
per-file clusters in web/handoff.py, hosts.py, web/tasks.py, forms.py.
UNPROVEN: runtime frequency of each swallow on owner machines.
