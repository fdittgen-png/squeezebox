// The equaliser of the Radio: the spectrum of what plays, the curve of the three filters and three points to set.
#pragma once
#include <memory>

#include "ui.h"

std::shared_ptr<Screen> make_eq_screen(App& a);
