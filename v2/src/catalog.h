#pragma once

#include <QVariantList>

namespace farm {

// A snapshot of the bundled reference catalog, independent of local user data.
QVariantList loadCatalog();

} // namespace farm
