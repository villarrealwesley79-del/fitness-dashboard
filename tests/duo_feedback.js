// Exercise the real editor with an isolated two-lift draft and controlled HTTP responses.
async (page) => {
    const done = page.locator('.set-row[data-ex="1"][data-set="0"] [data-field="done"]');
    const settle = () => page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const size = async (width, height) => {
        await page.setViewportSize({ width, height });
        await settle();
    };
    await size(951, 669);
    await page.locator('#exercise-jump button').nth(1).click();
    await settle();
    const position = () => done.evaluate(el => el.getBoundingClientRect().top);
    const top = await position();
    await done.click();
    await page.waitForTimeout(450);
    if (!await done.isChecked() || Math.abs(await position() - top) > 1) throw Error('Set moved on check');
    if (await page.locator('.lift-progress').nth(1).getAttribute('aria-valuenow') !== '1') throw Error('Missing progress');
    for (const [w, h] of [[466, 678], [669, 951], [320, 568], [951, 669]]) {
        await size(w, h);
        if (!await done.evaluate(el => {
            const b = el.getBoundingClientRect();
            return el.checked && document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === el;
        })) throw Error('Set not reachable after resize to ' + w);
    }
    await done.press('Space');
    if (await done.isChecked()) throw Error('Undo did not stick');
    const checks = page.locator('input[data-field="done"]');
    const fields = await checks.all();
    for (const check of fields.slice(0, 3)) await check.check();
    await size(320, 568);
    const last = fields.at(-1);
    await last.evaluate(el => {
        const pane = el.closest('.modal-body');
        pane.scrollTop = pane.scrollHeight;
    });
    await settle();
    const bottom = (await last.boundingBox()).y;
    await last.click();
    await settle();
    if (!await last.isChecked() || Math.abs((await last.boundingBox()).y - bottom) > 1) {
        throw Error('Shorter preview moved the last set');
    }
    await size(951, 669);
    for (const check of fields.slice(3, -1)) await check.check();
    if (await page.locator('.lift-complete').count() !== 2) throw Error('Lifts missing completion');
    let saves = 0;
    const route = '**/api/complete-workout';
    await page.route(route, async r => {
        const body = r.request().postDataJSON();
        const sets = body.exercises.flatMap(e => e.sets);
        saves++;
        await r.fulfill({ json: {
            status: 'success', sync_status: 'inserted', workout_id: body.client_workout_id,
            receipt: {
                exercises_count: 2, total_sets: sets.length, total_volume: 5400,
                records: [{machine:'Chest Press', previous_e1rm:100, e1rm:120}],
            },
        }});
    });
    await page.locator('#btn-complete-workout').click();
    await page.locator('#modal-workout-saved[data-finish="record"]').waitFor({ timeout: 4500 });
    const label = await page.locator('#saved-records').innerText();
    if (!label.includes('Chest Press') || !label.includes('100 → 120 lb') ||
        !label.includes('Estimated one-rep max') || saves !== 1) throw Error('Incorrect record');
    await page.locator('#btn-saved-dismiss').click();
    await page.locator('#tab-history.active').waitFor();
    await page.unroute(route);
    await size(390, 844);
    return 'Workout feedback verified';
}
