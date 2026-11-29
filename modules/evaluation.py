import json
import re
import time

import config





# systems in the order of the tables
OLD = "old index"
LUCENE = "Lucene"
LUCENE_FIELDS = "Lucene + fields"
GOOGLE = "Google"
DOMAIN = "a-z-animals"
NO_RESULTS = "no results"           # system which returns nothing, only in the confusion matrix table

EXAMPLE_SYSTEMS = (OLD, LUCENE_FIELDS)      # old and new index, precision and recall after every result are shown for them

TIME_REPEATS = 5            # every query is run more times, the average time is used
RECALL_LEVELS = [level / 10 for level in range(11)]     # 11 standard recall levels (TREC): 0.0, 0.1 ... 1.0

ANIMAL_URL_REGEX = re.compile(r"a-z-animals\.com/animals/([a-z0-9-]+)")         # URL from Google / a-z search -> slug





def load_queries():
    with open(config.EVALUATION_QUERIES_FILE, encoding="utf-8") as f:
        return json.load(f)["queries"]


def url_to_slug(url):
    # https://a-z-animals.com/animals/arctic-fox/ -> arctic-fox, other pages (blog articles) stay as they are, they are never relevant
    match = ANIMAL_URL_REGEX.search(url.lower())
    if match:
        return match.group(1)
    return url


def load_external():
    # system, query id, rank, url -> {system: {query id: [slug, ...]}}
    if not config.EVALUATION_EXTERNAL_FILE.exists():
        return {}

    results = {}
    with open(config.EVALUATION_EXTERNAL_FILE, encoding="utf-8") as f:
        next(f)                 # header
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue

            system, query_id, rank, url = line.split("\t")
            results.setdefault(system, {}).setdefault(query_id, []).append((int(rank), url_to_slug(url)))

    # animal page and its pictures page are one result
    for system in results:
        for query_id, ranked in results[system].items():
            slugs = []
            for rank, slug in sorted(ranked):
                if slug not in slugs:
                    slugs.append(slug)
            results[system][query_id] = slugs
    return results


def collection_size():
    # number of a-z animals (one per line in the extractor output), all evaluated systems search only these animals
    if not config.EXTRACTED_FILE.exists():
        return None
    with open(config.EXTRACTED_FILE, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def folder_size(folder):
    # size of all files in the folder in bytes
    return sum(path.stat().st_size for path in folder.iterdir() if path.is_file())





# metrics, results = list of slugs from the best, relevant = set of slugs

def precision_at(results, relevant, k):
    found = 0
    for slug in results[:k]:
        if slug in relevant:
            found += 1
    return found / k


def recall_at(results, relevant, k):
    found = 0
    for slug in results[:k]:
        if slug in relevant:
            found += 1
    return found / len(relevant)


def reciprocal_rank(results, relevant):
    # 1 / position of the first relevant result, 0 if there is none
    for rank, slug in enumerate(results, 1):
        if slug in relevant:
            return 1 / rank
    return 0.0


def f_measure(precision, recall, beta=1.0):
    # weighted harmonic mean of precision and recall, beta = 1 is F1, beta < 1 prefers precision, beta > 1 recall
    denominator = beta ** 2 * precision + recall
    if denominator == 0:
        return 0.0
    return (beta ** 2 + 1) * precision * recall / denominator


def precision_recall_points(results, relevant):
    # precision and recall after every result: (rank, is relevant, precision, recall), the points of the precision-recall curve
    points = []
    found = 0
    for rank, slug in enumerate(results, 1):
        if slug in relevant:
            found += 1
        points.append((rank, slug in relevant, found / rank, found / len(relevant)))
    return points


def interpolated_precision(points, level):
    # the highest precision at this or a higher recall, 0 if the system never reaches this recall
    best = 0.0
    for rank, is_relevant, precision, recall in points:
        if recall >= level - 1e-9:          # float tolerance, recall 3 / 10 must reach the level 0.3
            best = max(best, precision)
    return best


def eleven_point_precisions(results, relevant):
    # interpolated precision at the 11 recall levels 0.0, 0.1 ... 1.0
    points = precision_recall_points(results, relevant)
    return [interpolated_precision(points, level) for level in RECALL_LEVELS]


def average_precision(results, relevant):
    # average of the precision at every relevant result, relevant animals which were not returned count as 0
    total = 0.0
    for rank, is_relevant, precision, recall in precision_recall_points(results, relevant):
        if is_relevant:
            total += precision
    return total / len(relevant)


def set_measures(results, relevant, collection_size):
    # returned results as a set against the whole collection: confusion matrix and the measures computed from it
    true_positive = len(set(results) & relevant)
    false_positive = len(results) - true_positive
    false_negative = len(relevant) - true_positive
    true_negative = collection_size - true_positive - false_positive - false_negative

    sensitivity = true_positive / (true_positive + false_negative)          # = recall
    specificity = true_negative / (true_negative + false_positive)
    return {
        "TP": true_positive,
        "FP": false_positive,
        "FN": false_negative,
        "TN": true_negative,
        "Accuracy": (true_positive + true_negative) / collection_size,
        "Specificity": specificity,
        "Fall-out": false_positive / (true_negative + false_positive),
        "BACC": (sensitivity + specificity) / 2,
    }


def pool(rankings, k):
    # pooling: union of the top k results of all systems, only these animals would be judged by hand
    pooled = set()
    for ranked in rankings:
        pooled.update(ranked[:k])
    return pooled


def evaluate(results, relevant, collection_size=None):
    # all measures of one system for one query, computed from the top 10 results
    top = results[:config.EVALUATION_TOP_K]
    scores = {
        "P@5": precision_at(top, relevant, 5),
        "P@10": precision_at(top, relevant, 10),
        "R@10": recall_at(top, relevant, 10),
        "RR": reciprocal_rank(top, relevant),
        "AP": average_precision(top, relevant),
        "levels": eleven_point_precisions(top, relevant),
    }
    scores["F1@10"] = f_measure(scores["P@10"], scores["R@10"])
    scores["P11"] = average(scores["levels"])
    if collection_size:
        scores.update(set_measures(top, relevant, collection_size))
    return scores


# (key in scores, column name), mean of RR is MRR and mean of AP is MAP
SUMMARY_METRICS = [("P@5", "P@5"), ("P@10", "P@10"), ("R@10", "R@10"), ("F1@10", "F1@10"), ("RR", "MRR"), ("AP", "MAP"), ("P11", "P11")]
COUNT_METRICS = ["TP", "FP", "FN", "TN"]
RATE_METRICS = ["Accuracy", "Specificity", "Fall-out", "BACC"]





def timed(function, repeats=TIME_REPEATS):
    # result of the function and its average time in ms, the first run warms up caches
    result = function()
    start = time.perf_counter()
    for _ in range(repeats):
        function()
    milliseconds = (time.perf_counter() - start) * 1000 / repeats
    return result, milliseconds


def run_old(queries):
    # old index from part 1 with the best scoring from part 1, returns (runs, index info)
    from modules import search as old_search

    index = old_search.load_index()
    if index is None:
        return None, None

    runs = {}
    for query in queries:
        def function():
            return old_search.search(query["text"], index, config.OLD_SCORING, config.OLD_IDF, top_k=config.EVALUATION_TOP_K)

        results, milliseconds = timed(function)
        runs[query["id"]] = ([doc["slug"] for score, doc in results], milliseconds)

    info = {"documents": len(index["docs"]), "size": folder_size(config.INDEX_DIR)}
    return runs, info


def run_lucene(queries):
    # the same text as in the old index and the query with fields (if it has one), only a-z records (source:az) like the other systems
    from modules import lucene_search
    from modules.spark_join import SOURCE_AZ

    prepared = lucene_search.prepare()
    if prepared is None:
        return None, None, None
    searcher, parsers = prepared

    def lucene_run(text):
        def function():
            return lucene_search.search(text, searcher, parsers, top_k=config.EVALUATION_TOP_K, source=SOURCE_AZ)

        (results, total, search_ms), milliseconds = timed(function)
        return [result["slug"] for result in results], milliseconds

    text_runs = {}
    field_runs = {}
    for query in queries:
        text_runs[query["id"]] = lucene_run(query["text"])
        field_runs[query["id"]] = lucene_run(query["lucene"] or query["text"])

    info = {"documents": searcher.getIndexReader().numDocs(), "size": folder_size(config.LUCENE_INDEX_DIR)}
    return text_runs, field_runs, info





def average(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def format_table(header, rows, wiki=False):
    # aligned text table, or DokuWiki table (^ header ^, | cell |) which can be pasted to the wiki
    if wiki:
        lines = ["^ " + " ^ ".join(header) + " ^"]
        for row in rows:
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)

    widths = []
    for column in range(len(header)):
        widths.append(max(len(str(row[column])) for row in [header] + rows))

    lines = []
    for row in [header] + rows:
        cells = []
        for column, cell in enumerate(row):
            cells.append(f"{cell:<{widths[column]}}")
        lines.append(" " + "  ".join(cells).rstrip())
    lines.insert(1, " " + "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def number(value, decimals=2):
    return f"{value:.{decimals}f}"


def mark(slug, relevant, wiki):
    # relevant results are marked with * (bold in the wiki)
    if slug not in relevant:
        return slug
    if wiki:
        return f"**{slug}**"
    return f"*{slug}"


def summary_table(systems, queries, scores, wiki):
    header = ["System"] + [name for key, name in SUMMARY_METRICS]
    rows = []
    for system in systems:
        row = [system]
        for key, name in SUMMARY_METRICS:
            row.append(number(average([scores[system][query["id"]][key] for query in queries])))
        rows.append(row)
    return format_table(header, rows, wiki)


def levels_table(systems, query_ids, scores, wiki):
    # interpolated precision at the 11 recall levels averaged over the queries, the precision-recall curve as a table
    header = ["Recall"] + systems
    rows = []
    for index, level in enumerate(RECALL_LEVELS):
        row = [number(level, 1)]
        for system in systems:
            row.append(number(average([scores[system][query_id]["levels"][index] for query_id in query_ids])))
        rows.append(row)

    row = ["P11"]
    for system in systems:
        row.append(number(average([scores[system][query_id]["P11"] for query_id in query_ids])))
    rows.append(row)
    return format_table(header, rows, wiki)


def per_query_table(systems, queries, scores, metric, wiki):
    header = ["Query", "Relevant"] + systems
    rows = []
    for query in queries:
        row = [f"{query['id']} {query['text']}", str(len(query["relevant"]))]
        for system in systems:
            row.append(number(scores[system][query["id"]][metric]))
        rows.append(row)
    return format_table(header, rows, wiki)


def curve_table(systems, query, results, wiki):
    # result, precision and recall after every result (rank) of the example systems
    relevant = set(query["relevant"])
    header = ["Rank"]
    points = {}
    for system in systems:
        header += [system, "P", "R"]
        points[system] = precision_recall_points(results[system][query["id"]][:config.EVALUATION_TOP_K], relevant)

    rows = []
    for rank in range(config.EVALUATION_TOP_K):
        row = [str(rank + 1)]
        for system in systems:
            if rank >= len(points[system]):
                row += ["", "", ""]
                continue
            slug = results[system][query["id"]][rank]
            position, is_relevant, precision, recall = points[system][rank]
            row += [mark(slug, relevant, wiki), number(precision), number(recall)]
        rows.append(row)
    return format_table(header, rows, wiki)


def confusion_table(systems, queries, scores, size, wiki):
    # confusion matrix of the top 10 against the whole collection, averaged over the queries
    # the last row is a system which returns nothing, its accuracy, specificity and fall-out are as good as of the real systems
    header = ["System"] + COUNT_METRICS + RATE_METRICS
    measures = {}
    for system in systems:
        measures[system] = [scores[system][query["id"]] for query in queries]
    measures[NO_RESULTS] = [set_measures([], set(query["relevant"]), size) for query in queries]

    rows = []
    for system in systems + [NO_RESULTS]:
        row = [system]
        for metric in COUNT_METRICS:
            row.append(number(average([query_scores[metric] for query_scores in measures[system]]), 1))
        for metric in RATE_METRICS:
            row.append(number(average([query_scores[metric] for query_scores in measures[system]]), 3))
        rows.append(row)
    return format_table(header, rows, wiki)


def pool_table(systems, queries, results, wiki):
    # how many relevant animals the pool of the top 10 of all systems contains, the rest would be judged as not relevant
    header = ["Query", "Returned", "Pool", "Relevant", "Relevant in pool", "Missed by pool"]
    rows = []
    totals = [0, 0, 0, 0, 0]
    for query in queries:
        rankings = [results[system][query["id"]] for system in systems]
        returned = sum(len(ranked[:config.EVALUATION_TOP_K]) for ranked in rankings)
        pooled = pool(rankings, config.EVALUATION_TOP_K)
        relevant = set(query["relevant"])
        in_pool = len(relevant & pooled)

        counts = [returned, len(pooled), len(relevant), in_pool, len(relevant) - in_pool]
        for index, count in enumerate(counts):
            totals[index] += count
        rows.append([f"{query['id']} {query['text']}"] + [str(count) for count in counts])

    rows.append(["Total"] + [str(count) for count in totals])
    return format_table(header, rows, wiki)


def pooled_recall_table(systems, queries, results, wiki):
    # recall with all relevant animals and with only the relevant animals from the pool (as if the judgments were made by pooling)
    header = ["System", "R@10 (all relevant)", "R@10 (relevant in pool)"]
    pools = {}
    for query in queries:
        pools[query["id"]] = pool([results[system][query["id"]] for system in systems], config.EVALUATION_TOP_K)

    rows = []
    for system in systems:
        full = []
        pooled = []
        for query in queries:
            ranked = results[system][query["id"]]
            relevant = set(query["relevant"])
            relevant_in_pool = relevant & pools[query["id"]]
            full.append(recall_at(ranked, relevant, config.EVALUATION_TOP_K))
            pooled.append(recall_at(ranked, relevant_in_pool, config.EVALUATION_TOP_K) if relevant_in_pool else 0.0)
        rows.append([system, number(average(full)), number(average(pooled))])
    return format_table(header, rows, wiki)


def system_table(systems, info, times, wiki):
    # time and space: documents in the index, size of the index on disk and average time of one query
    header = ["System", "Documents in index", "Index size (MB)", "Time per query (ms)"]
    rows = []
    for system in systems:
        if system not in info:
            continue
        rows.append([
            system,
            str(info[system]["documents"]),
            number(info[system]["size"] / 1024 / 1024),
            number(average(list(times[system].values())), 1),
        ])
    return format_table(header, rows, wiki)


def top_results_table(systems, query, results, wiki, top=5):
    # top 5 of every system, relevant results are marked
    header = ["Rank"] + systems
    relevant = set(query["relevant"])
    rows = []
    for rank in range(top):
        row = [str(rank + 1)]
        for system in systems:
            ranked = results[system][query["id"]]
            if rank >= len(ranked):
                row.append("")
            else:
                row.append(mark(ranked[rank], relevant, wiki))
        rows.append(row)
    return format_table(header, rows, wiki)


def build_report(systems, queries, results, scores, times, info, size, wiki=False):
    parts = []
    query_ids = [query["id"] for query in queries]
    top_k = config.EVALUATION_TOP_K

    parts.append(f"Summary (average over {len(queries)} queries, top {top_k}, MRR = mean of RR, MAP = mean of AP)")
    parts.append(summary_table(systems, queries, scores, wiki))

    parts.append(f"\nInterpolated precision at 11 recall levels (average over {len(queries)} queries, P11 = 11-point average precision)")
    parts.append(levels_table(systems, query_ids, scores, wiki))

    parts.append("\nP@10 per query")
    parts.append(per_query_table(systems, queries, scores, "P@10", wiki))

    parts.append("\nAP (average precision) per query")
    parts.append(per_query_table(systems, queries, scores, "AP", wiki))

    parts.append("\nRR (1 / rank of the first relevant result) per query")
    parts.append(per_query_table(systems, queries, scores, "RR", wiki))

    example = None
    for query in queries:
        if query["id"] == config.EVALUATION_EXAMPLE_QUERY:
            example = query
    example_systems = [system for system in EXAMPLE_SYSTEMS if system in systems]
    if example and example_systems:
        parts.append(f"\nExample {example['id']} ({example['text']}, {len(example['relevant'])} relevant): precision and recall after every result (* = relevant)")
        parts.append(curve_table(example_systems, example, results, wiki))
        parts.append(f"\nExample {example['id']}: interpolated precision at 11 recall levels")
        parts.append(levels_table(systems, [example["id"]], scores, wiki))

    if size:
        parts.append(f"\nConfusion matrix of the top {top_k} (collection of {size} animals, average over {len(queries)} queries)")
        parts.append(confusion_table(systems, queries, scores, size, wiki))

    parts.append(f"\nPooling (top {top_k} of {len(systems)} systems)")
    parts.append(pool_table(systems, queries, results, wiki))
    parts.append("")
    parts.append(pooled_recall_table(systems, queries, results, wiki))

    if info:
        parts.append("\nTime and space")
        parts.append(system_table(systems, info, times, wiki))

    parts.append("\nTop 5 per query (* = relevant)")
    for query in queries:
        lucene_query = query["lucene"] or query["text"]
        parts.append(f"\n{query['id']}: {query['need']}")
        parts.append(f" text query:   {query['text']}")
        parts.append(f" Lucene query: {lucene_query}")
        parts.append(top_results_table(systems, query, results, wiki))

    return "\n".join(parts)





def run():
    queries = load_queries()
    size = collection_size()

    results = {}        # system -> query id -> list of slugs
    times = {}          # system -> query id -> ms
    info = {}           # system -> documents and size of its index

    old_runs, old_info = run_old(queries)
    if old_runs:
        results[OLD] = {query_id: slugs for query_id, (slugs, ms) in old_runs.items()}
        times[OLD] = {query_id: ms for query_id, (slugs, ms) in old_runs.items()}
        info[OLD] = old_info

    text_runs, field_runs, lucene_info = run_lucene(queries)
    if text_runs:
        for system, runs in ((LUCENE, text_runs), (LUCENE_FIELDS, field_runs)):
            results[system] = {query_id: slugs for query_id, (slugs, ms) in runs.items()}
            times[system] = {query_id: ms for query_id, (slugs, ms) in runs.items()}
            info[system] = lucene_info

    # Google and a-z search can not be run from the program, their results are written by hand
    external = load_external()
    for system in (GOOGLE, DOMAIN):
        if system in external:
            results[system] = {query["id"]: external[system].get(query["id"], []) for query in queries}

    systems = [system for system in (OLD, LUCENE, LUCENE_FIELDS, GOOGLE, DOMAIN) if system in results]
    if not systems:
        print("Nothing to evaluate - build the indexes first")
        return

    scores = {}
    for system in systems:
        scores[system] = {}
        for query in queries:
            scores[system][query["id"]] = evaluate(results[system][query["id"]], set(query["relevant"]), size)

    print()
    print(build_report(systems, queries, results, scores, times, info, size))

    with open(config.EVALUATION_RESULTS_FILE, "w", encoding="utf-8") as f:
        f.write(build_report(systems, queries, results, scores, times, info, size))
        f.write("\n\n\n===== DokuWiki tables =====\n\n")
        f.write(build_report(systems, queries, results, scores, times, info, size, wiki=True))
        f.write("\n")
    print(f"\nSaved -> {config.EVALUATION_RESULTS_FILE}")
