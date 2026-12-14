import numpy as np

from linux_analysis import parse_minute_features
from log_parsing import TemplateParser, mask, parse_hdfs_line
from sclad import SCLAD, elbow_k, to_document


def test_hdfs_line_and_mask():
    line = "081109 203518 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_-1608999687919862906 src: /10.250.19.102:54106 dest: /10.250.19.102:50010"
    level, comp, content = parse_hdfs_line(line)
    assert level == "INFO" and comp == "dfs.DataNode$DataXceiver"
    assert mask(content) == "Receiving block <BLK> src: <IP> dest: <IP>"


def test_regex_parser_groups_same_statement():
    p = TemplateParser(use_drain3=False)
    a = p.template_id("c", "Deleting block blk_1 file /x/1")
    b = p.template_id("c", "Deleting block blk_22 file /x/2")
    c = p.template_id("c", "Served block blk_1 to /10.0.0.1")
    assert a == b != c


def test_elbow_picks_knee():
    assert elbow_k([100, 40, 15, 12, 10, 9], [1, 2, 3, 4, 5, 6]) == 3


def test_sclad_flags_rare_sequence():
    rng = np.random.default_rng(0)
    docs = [to_document([1, 2, 3, 2, 4]) for _ in range(300)] + [to_document([5, 6, 6, 7]) for _ in range(300)]
    docs += [to_document(list(rng.choice([1, 2, 3, 4], 5))) for _ in range(50)]
    docs.append(to_document([9, 9, 9, 8, 1]))   # never-seen templates
    model = SCLAD(k_std=3, k_range=(2, 6)).fit(docs)
    flags, z = model.score(docs)
    assert flags[-1] == 1
    assert flags[:600].sum() == 0


def test_linux_minute_features():
    lines = [
        "Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure; logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=218.188.2.4",
        "Jun 14 15:16:02 combo sshd(pam_unix)[19937]: check pass; user unknown",
        "Jun 14 15:16:40 combo sshd(pam_unix)[19940]: authentication failure; logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=218.188.2.4",
        "Jun 14 15:17:00 combo su(pam_unix)[1]: session opened for user news by (uid=0)",
    ]
    keys, X = parse_minute_features(lines)
    assert len(keys) == 2
    assert X[0].tolist() == [3, 2, 1, 1]
    assert X[1].tolist() == [1, 0, 0, 0]


def test_sclad_small_cluster_extension():
    docs = [to_document([1, 2, 3]) for _ in range(500)] + [to_document([4, 5, 6]) for _ in range(500)]
    docs += [to_document([7, 8, 7]) for _ in range(20)]   # a small group of identical anomalies
    plain = SCLAD(k_std=3, n_clusters=3).fit(docs)
    assert plain.score(docs)[0][-20:].sum() == 0          # paper version misses them
    plain.min_cluster_frac = 0.05
    assert plain.score(docs)[0][-20:].sum() == 20         # extension catches them
    assert plain.score(docs)[0][:1000].sum() == 0
