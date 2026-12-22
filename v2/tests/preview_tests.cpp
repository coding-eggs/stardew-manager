#include "preview.h"
#include <QCoreApplication>
#include <QDebug>
#include <QSet>
#define CHECK(expr) do { if (!(expr)) { qCritical() << "Failed" << #expr << __LINE__; return 1; } } while(0)

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    Preview model;
    CHECK(model.catalog().size() == 66 && model.presets().size() == 8);
    QSet<QString> keys;
    int children = 0;
    for (const auto &record : model.catalog()) {
        auto item = record.toMap();
        CHECK(!item["name"].toString().isEmpty());
        CHECK(!item["original"].toString().isEmpty());
        CHECK(!item["version"].toString().isEmpty());
        CHECK(!item["translation"].toString().isEmpty());
        const auto key = item["key"].toString();
        CHECK(!keys.contains(key));
        keys.insert(key);
        for (const auto &child : item["children"].toList()) {
            CHECK(child.toMap()["parentKey"] == key);
            children++;
        }
    }
    CHECK(children == 15 && !keys.contains("5098"));
    CHECK(model.entry("3753")["children"].toList().size() == 7);
    for (const auto &p : model.presets())
        for (const auto &root : p.toMap()["roots"].toStringList())
            CHECK(!model.entry(root).isEmpty());
    CHECK(!model.dirty() && model.selected().size() == 7);
    model.toggle("169");
    model.setChinese(false);
    model.switchTo(1);
    CHECK(!model.dirty() && model.chinese());
    model.switchTo(0);
    CHECK(model.added() == QStringList{"169"} && model.chineseChanged());
    model.revert();
    CHECK(!model.dirty() && model.chinese());
    model.toggle("f135999");
    model.toggle("f136000");
    CHECK(!model.selected().contains("f135999") && model.selected().contains("f136000"));
    model.toggle("f136000");
    CHECK(!model.selected().contains("f136000") && model.selected().contains("3753"));
    model.toggle("f136001");
    for (const auto &key : QStringList{"7000","f127365"})
        if (!model.selected().contains(key)) model.toggle(key);
    CHECK(model.selected().contains("7000") && model.selected().contains("f127365") && model.selected().contains("f136001"));
    model.toggle("7000");
    CHECK(model.selected().contains("f127365") && model.selected().contains("f136001"));
    model.toggle("3753");
    CHECK(!model.selected().contains("f136001") && !model.selected().contains("f127365"));
    model.apply();
    CHECK(!model.dirty());
    CHECK(!model.create("三村大合集",-1).isEmpty());
    CHECK(model.create("空白", -1).isEmpty() && model.selected().isEmpty());
    model.toggle("18176");
    CHECK(model.selected().contains("5787"));
    model.toggle("20599");
    model.toggle("10021");
    CHECK(!model.conflicts().isEmpty());
    model.apply();
    CHECK(model.dirty());
    model.toggle("10021");
    model.toggle("20236");
    CHECK(!model.selected().contains("20236"));
    const auto draft = model.selected();
    CHECK(model.create("副本", -2).isEmpty());
    CHECK(model.selected() == draft && !model.dirty());
    Preview fresh;
    CHECK(fresh.profiles().size() == 3 && !fresh.dirty());
    const QVariantMap original{{"name", "旧版"}, {"revision", "rev1"}, {"roots", QStringList{"f136000"}}, {"chinese", true}};
    const QVariantMap snapshot{{"profiles", QVariantList{original}}, {"catalog", fresh.catalog()}};
    model.sync(snapshot);
    CHECK(!model.dirty() && !model.pending());
    model.toggle("3753");
    CHECK(model.selected().isEmpty() && model.pending());
    model.sync(snapshot);
    CHECK(model.selected().isEmpty() && model.dirty());
    model.revert();
    model.toggle("f136000");
    CHECK(model.selected()==QStringList{"3753"});

    // Two independent radio groups. Skip unavailable or manual candidates
    // and keep a later selection even if an earlier sibling is available.
    auto manual = model.entry("f135999");
    manual["manual"] = true;
    QVariantMap other{{"key","map-a"}, {"name","A"}, {"single",true}, {"groupTitle","第二组"}};
    auto alternative = other;
    alternative["key"] = "map-b";
    alternative["name"] = "B";
    const QVariantList choices{manual, model.entry("f136000"), model.entry("f136001"),
                               other, alternative, model.entry("7000")};
    const auto empty = model.childProgress(choices, {}, {});
    CHECK(empty["total"].toInt() == 3 && empty["count"].toInt() == 0);
    CHECK((empty["missing"].toStringList() == QStringList{"f136000","map-a","7000"}));
    CHECK((empty["defaults"].toStringList() == QStringList{model.entry("f136000")["name"].toString(),"A"}));
    const auto partial = model.childProgress(choices, {"map-b","7000"}, {});
    CHECK(partial["count"].toInt() == 2 && partial["missing"].toStringList() == QStringList{"f136000"});
    CHECK(model.childProgress(choices, {"f136001","map-b","7000"}, {})["missing"].toStringList().isEmpty());
    return 0;
}
