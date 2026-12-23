"""Real UI navigation; the saved connection owns both BACnet endpoints."""
from playwright.sync_api import expect


def go(page,view):
    if page.locator("#workspaceDialog").is_visible():page.locator("#dialogClose").click()
    link=page.locator(f'#navigation [data-view="{view}"]')
    if not link.is_visible():page.locator('#menuToggle').click()
    link.click()


async def go_async(page,view):
    if await page.locator("#workspaceDialog").is_visible():await page.locator("#dialogClose").click()
    link=page.locator(f'#navigation [data-view="{view}"]')
    if not await link.is_visible():await page.locator('#menuToggle').click()
    await link.click()


def select_target(page,address,instance=None,transport="ipv4",name="試験接続先"):
    go(page,'connections');page.locator('#destinationNew').click()
    expect(page.locator('#view-connection-edit')).to_be_visible()
    page.locator('#destinationName').fill(name);page.locator('#destinationAddress').fill(address)
    page.locator('#destinationInstance').fill('' if instance is None else str(instance))
    if page.locator('#networkTransport').input_value()!=transport:page.locator('#networkTransport').select_option(transport)
    with page.expect_response(lambda r:r.url.endswith('/api/connections/apply')) as saved:page.locator('#networkApply').click()
    assert saved.value.status==200,saved.value.text()
    expect(page.locator('#destinationRows')).to_contain_text(name)
    expect(page.locator('#contextEndpoint')).to_contain_text(address)
    go(page,'devices');page.locator('#discoveryScope').select_option('selected')


async def select_target_async(page,address,instance=None,transport="ipv4",name="試験接続先"):
    from playwright.async_api import expect as aexpect
    await go_async(page,'connections');await page.locator('#destinationNew').click()
    await aexpect(page.locator('#view-connection-edit')).to_be_visible()
    await page.locator('#destinationName').fill(name);await page.locator('#destinationAddress').fill(address)
    await page.locator('#destinationInstance').fill('' if instance is None else str(instance))
    if await page.locator('#networkTransport').input_value()!=transport:await page.locator('#networkTransport').select_option(transport)
    async with page.expect_response(lambda r:r.url.endswith('/api/connections/apply')) as saved:await page.locator('#networkApply').click()
    response=await saved.value
    assert response.status==200,await response.text()
    await aexpect(page.locator('#contextEndpoint')).to_contain_text(address)
    await go_async(page,'devices');await page.locator('#discoveryScope').select_option('selected')


def assert_light_theme(page):
    expect(page.locator('html')).to_have_attribute('data-theme','light')
    assert page.locator('#themeToggle').count()==0


def row_action(page,row,label):
    row.locator('[data-row-menu]').click()
    page.locator('#rowMenu').get_by_role('menuitem',name=label,exact=True).click()


def expect_no_write_gate(page):
    # The action is no longer required. Keep old tests asserting the new contract.
    expect(page.locator('#armToggle,#dialogArm')).to_have_count(0)


def click_sidebar(page, control_id):
    """Use the visible mobile navigation just as a user would; never force clicks."""
    if page.locator('#workspaceDialog').is_visible():
        page.locator('#dialogClose').click()
    control=page.locator("#"+control_id)
    opened=not control.is_visible()
    if opened:
        page.locator("#menuToggle").click()
        expect(page.locator("#menuToggle")).to_have_attribute("aria-expanded","true")
    expect(control).to_be_visible()
    control.click()
    if opened:
        page.locator("#menuToggle").click()
        expect(page.locator("#menuToggle")).to_have_attribute("aria-expanded","false")
        expect(page.locator("#main")).to_be_visible()
